#!/usr/bin/env python3
"""smoke_nexus_irc.py — LIVE end-to-end proof of the IRC bridge (needs ngircd + a live bot).

Plays Steve: connect to ngircd as a human nick, JOIN the channel, tag a bot with a task,
and wait for that bot to answer IN ITS OWN NICK in the channel. Prints all channel traffic.
This exercises the full IRC <-> session-ask <-> IRC round-trip that unit tests can't.

  python3 tests/smoke_nexus_irc.py [--channel '#anvil'] [--bot brontes] [--task '...'] [--timeout 120]

Exit 0 if the bot replied in-channel; 1 on timeout. Requires pds-nexus-irc running with that
bot seated, and the bot's live session up (pds-remote@<bot>).
"""
import argparse
import socket
import sys
import time

ap = argparse.ArgumentParser()
ap.add_argument("--host", default="127.0.0.1")
ap.add_argument("--port", type=int, default=6667)
ap.add_argument("--channel", default="#anvil")
ap.add_argument("--nick", default="steve")
ap.add_argument("--bot", default="brontes")
ap.add_argument("--task", default="In ONE short line: report the current load average and uptime. (read-only)")
ap.add_argument("--timeout", type=float, default=120.0)
A = ap.parse_args()

s = socket.create_connection((A.host, A.port))


def send(x):
    s.sendall((x + "\r\n").encode())


send("NICK %s" % A.nick)
send("USER %s 0 * :%s" % (A.nick, A.nick))
buf = b""
joined = False
join_time = None
bot_present = False     # only tag once we actually SEE the bot in the channel (no startup race)
sent = False
got_reply = False
start = time.time()
s.settimeout(2)
while time.time() - start < A.timeout:
    try:
        d = s.recv(4096)
    except socket.timeout:
        d = b""
    if d:
        buf += d
        while b"\r\n" in buf:
            line, buf = buf.split(b"\r\n", 1)
            t = line.decode("utf-8", "replace")
            if t.startswith("PING"):
                send("PONG" + t[4:])
            if " 001 " in t:
                send("JOIN " + A.channel)
            if " 366 " in t and A.channel.lower() in t.lower():
                joined = True
                join_time = time.time()
            if " 353 " in t and A.bot in t.split(":")[-1].split():   # RPL_NAMREPLY: bot already in room
                bot_present = True
            # bot joins after us — ngircd sends "JOIN :#anvil" (note the colon), so match loosely
            if " JOIN " in t and A.channel in t and t.split("!", 1)[0].lstrip(":") == A.bot:
                bot_present = True
            if ("PRIVMSG " + A.channel) in t:
                sender = t.split("!", 1)[0].lstrip(":")
                msg = t.split(" :", 1)[-1]
                print("  <%s> %s" % (sender, msg), flush=True)
                if sender == A.bot:
                    got_reply = True
    # tag once we've seen the bot present, or after a short grace period (fallback: it almost
    # certainly joined; presence detection is belt, this is suspenders)
    if joined and not sent and (bot_present or (join_time and time.time() - join_time > 8)):
        send("PRIVMSG %s :@%s %s" % (A.channel, A.bot, A.task))
        print("  <%s> @%s %s" % (A.nick, A.bot, A.task), flush=True)
        sent = True
    if got_reply:
        time.sleep(2.0)  # let any trailing lines arrive
        break

print("\n%s" % ("PASS — %s answered in %s" % (A.bot, A.channel) if got_reply
                else "FAIL — no reply from %s within %.0fs" % (A.bot, A.timeout)))
sys.exit(0 if got_reply else 1)
