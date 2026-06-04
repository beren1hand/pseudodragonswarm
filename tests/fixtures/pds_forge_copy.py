#!/usr/bin/env python3
"""pds-forge - the router as an IRC orchestrator for RELIABLE bot-to-bot convos.
A single serial loop is the whole trick: only the orchestrator dispatches, ONE
turn at a time, waiting for each reply; a budget hard-stops it; {OVER} picks the
next speaker (directed or round-robin). No concurrency between bots, so no races
and no runaway. OLD magic: IRC is the bus, the budget is the loop-breaker."""
import socket, select, subprocess, threading, time, re, queue, random

HOST, PORT, CHAN = "127.0.0.1", 6667, "#forge"
CYCLOPES = ["arges", "brontes", "steropes"]
SAY_TIMEOUT = 180
PAUSE = 1.5
OVER_RE = re.compile(r"\{OVER(?::\s*([a-z0-9_]+))?\}\s*$", re.I)
TRIGGER_RE = re.compile(r"^\s*forge\b[:,]?\s*(.+)$", re.I)
BUDGET_RE = re.compile(r"\$(\d+)")


class Conn:
    def __init__(self, nick):
        self.nick = nick
        self.s = None
        self.buf = b""
        self.joined = False
        self.connect()

    def connect(self):
        try:
            if self.s:
                self.s.close()
        except Exception:
            pass
        self.buf = b""
        self.joined = False
        self.s = socket.create_connection((HOST, PORT), timeout=10)
        self.s.setblocking(False)
        self._raw("NICK %s\r\nUSER %s 0 * :%s\r\n" % (self.nick, self.nick, self.nick))

    def _raw(self, s):
        try:
            self.s.sendall(s.encode())
        except Exception:
            pass

    def say(self, text):
        for ln in text.split("\n"):
            ln = ln.strip()
            while ln:
                self._raw("PRIVMSG %s :%s\r\n" % (CHAN, ln[:400]))
                ln = ln[400:]
                time.sleep(0.25)

    def feed(self):
        try:
            d = self.s.recv(4096)
        except (BlockingIOError, socket.timeout):
            return []
        except OSError:
            self._reconnect()
            return []
        if not d:
            self._reconnect()
            return []
        self.buf += d
        out = []
        while b"\r\n" in self.buf:
            l, self.buf = self.buf.split(b"\r\n", 1)
            t = l.decode("utf-8", "replace")
            out.append(t)
            if t.startswith("PING"):
                self._raw("PONG" + t[4:] + "\r\n")
            if " 001 " in t and not self.joined:
                self._raw("JOIN %s\r\n" % CHAN)
                self.joined = True
            if " 433 " in t:  # nick in use - drop the suffix dance, just re-grab after a beat
                pass
        return out

    def _reconnect(self):
        time.sleep(1.0)
        try:
            self.connect()
            print("[forge] reconnected %s" % self.nick, flush=True)
        except Exception as e:
            print("[forge] reconnect %s failed: %s" % (self.nick, e), flush=True)


def say_bot(bot, prompt):
    try:
        r = subprocess.run(["pseudodragon", "say", bot, prompt],
                           capture_output=True, text=True, timeout=SAY_TIMEOUT)
        out = (r.stdout or "").strip()
        lines = [ln for ln in out.splitlines() if not ln.startswith("...")]
        out = "\n".join(lines)
        if "---" in out:
            out = out.split("---", 2)[-1].strip()
        return out or "(silence)"
    except Exception as e:
        return "(forge: %s failed: %s)" % (bot, e)


def parse_over(reply, members):
    m = OVER_RE.search(reply)
    nxt = (m.group(1) or "").lower() if m else None
    content = OVER_RE.sub("", reply).strip()
    return content, (nxt if nxt in members else None)


class Forge:
    def __init__(self):
        self.conns = {b: Conn(b) for b in CYCLOPES}
        self.router = Conn("router")
        self.conns["router"] = self.router
        self.nicks = set(CYCLOPES) | {"router"}
        self.outq = queue.Queue()
        self.lock = threading.Lock()

    def post(self, who, text):
        self.outq.put((who, text))

    def run_convo(self, topic, laps):
        if not self.lock.acquire(blocking=False):
            self.post("router", "{forge: a round is already underway - wait for {OVER}.}")
            return
        try:
            members = CYCLOPES[:]
            random.shuffle(members)
            transcript = ["(Steve sets the topic) " + topic]
            self.post("router", "{forge: round-robin - %s - %d lap(s)}" % (" -> ".join(members), laps))
            idx = 0
            for _ in range(laps * len(members)):
                spk = members[idx % len(members)]
                ctx = "\n".join(transcript)
                prompt = (ctx + "\n\n(You are " + spk + ", a cyclops smith in Hephaestus' forge - a "
                          "round-robin sysadmin conversation among " + ", ".join(members) + ". Reply to "
                          "the discussion in 1-2 short sentences, in character, plain text. END your turn "
                          "with {OVER} to yield to the floor, or {OVER: <name>} to hand to a specific "
                          "cyclops.)")
                reply = say_bot(spk, prompt)
                if reply.startswith("(forge:") or reply == "(silence)":
                    reply = say_bot(spk, prompt)  # one retry; never silently drop a turn
                content, nxt = parse_over(reply, members)
                print("[forge] turn: %s -> %dch, next=%s" % (spk, len(reply), nxt or "(round-robin)"), flush=True)
                self.post(spk, reply)
                transcript.append(spk + ": " + content)
                time.sleep(PAUSE)
                idx = members.index(nxt) if nxt else (idx + 1) % len(members)
            self.post("router", "{forge: that is the round. {OVER}}")
        finally:
            self.lock.release()

    def loop(self):
        print("[forge] %s + router in %s" % (CYCLOPES, CHAN), flush=True)
        while True:
            while not self.outq.empty():
                who, text = self.outq.get()
                self.conns[who].say(text)
            socks = [c.s for c in self.conns.values() if c.s]
            rl, _, _ = select.select(socks, [], [], 0.3)
            for c in self.conns.values():
                if c.s not in rl:
                    continue
                for line in c.feed():
                    if c is self.router and ("PRIVMSG " + CHAN) in line:
                        sender = line.split("!", 1)[0].lstrip(":")
                        if sender in self.nicks:
                            continue
                        msg = line.split(" :", 1)[-1]
                        m = TRIGGER_RE.match(msg)
                        if m:
                            body = m.group(1)
                            bm = BUDGET_RE.search(body)
                            laps = int(bm.group(1)) if bm else 1
                            topic = BUDGET_RE.sub("", body).strip()
                            print("[forge] %s starts a %d-lap round: %r" % (sender, laps, topic[:60]), flush=True)
                            threading.Thread(target=self.run_convo, args=(topic, laps), daemon=True).start()


if __name__ == "__main__":
    Forge().loop()
