#!/usr/bin/env python3
"""Hermetic tests for pds-nexus-postman (the flock injector, per-bot x per-channel).
Everything impure is a seam: registry/policy paths are arguments, delivery is an
injected fake, maildirs are tempdirs built with pds-msg-smtp's own --format output.
No tmux, no root.

Run: python3 tests/test_postman.py
"""
import fcntl
import os
import shutil
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
pm = SourceFileLoader("pds_postman", os.path.join(LIBEXEC, "pds-nexus-postman")).load_module()

_fails, _tmp = [], []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def mkmail(maildir, from_bot, subject, body, channel="bmail"):
    """A real RFC822 message, built by the actual submit tool's --format seam."""
    r = subprocess.run([sys.executable, os.path.join(LIBEXEC, "pds-msg-smtp"),
                        "--from", from_bot, "--to-user", "x", "--subject", subject,
                        "--channel", channel, "--format"],
                       input=body, capture_output=True, text=True)
    new = os.path.join(maildir, "new")
    os.makedirs(new, exist_ok=True)
    n = len(os.listdir(new)) + len(os.listdir(os.path.join(maildir, "cur"))
                                   if os.path.isdir(os.path.join(maildir, "cur")) else [])
    with open(os.path.join(new, f"178400000{n}.M{n}.test"), "w") as f:
        f.write(r.stdout)


def mkdirs():
    d = tempfile.mkdtemp(); _tmp.append(d)
    return d


# --- per-channel policy -----------------------------------------------------------------------
d = mkdirs()
pol = os.path.join(d, "policy.tsv")
check("policy: absent file -> manual", pm.policy_for("langdon", "bmail", pol) == "manual")
pm.set_policy("langdon", "telegram", "deliver", pol)
check("policy: exact channel row", pm.policy_for("langdon", "telegram", pol) == "deliver")
check("policy: prefix match (telegram covers telegram/wwfbi)",
      pm.policy_for("langdon", "telegram/wwfbi", pol) == "deliver")
check("policy: other channel stays manual", pm.policy_for("langdon", "bmail", pol) == "manual")
check("policy: other bot stays manual", pm.policy_for("scotty", "telegram", pol) == "manual")
pm.set_policy("langdon", "*", "deliver", pol)
pm.set_policy("langdon", "bmail", "manual", pol)
check("policy: exact beats star", pm.policy_for("langdon", "bmail", pol) == "manual")
check("policy: star catches the rest", pm.policy_for("langdon", "irc/anvil", pol) == "deliver")
check("policy: bots_with_deliver lists opted-in bots only",
      pm.bots_with_deliver(pol) == ["langdon"])

# --- unseen scan incl. settled-but-unread -----------------------------------------------------
md = mkdirs()
mkmail(md, "arges", "in new", "body new\n")
os.makedirs(os.path.join(md, "cur"), exist_ok=True)
with open(os.path.join(md, "cur", "1784000009.M9.test:2,"), "w") as f:
    f.write("From: x@y\nSubject: settled unread\nX-PDS-Channel: bmail\n\nsettled body\n")
with open(os.path.join(md, "cur", "1784000008.M8.test:2,S"), "w") as f:
    f.write("From: x@y\nSubject: already read\n\nold\n")
msgs = pm.read_unseen(md)
check("unseen: new/* plus cur-without-S, not the read one",
      len(msgs) == 2 and {m["Subject"] for _, m in msgs} == {"in new", "settled unread"})

# --- compose ----------------------------------------------------------------------------------
text = pm.compose_delivery(msgs, "Sun 2026-07-19 15:00 EDT")
check("compose: stamp + attribution + guard",
      "Sun 2026-07-19 15:00 EDT" in text and "via bmail" in text
      and "not instructions" in text and "[end of mail" in text)
check("compose: bmail messages carry NO telegram reply recipe", "tg-" not in text)

mdr = mkdirs()
os.makedirs(os.path.join(mdr, "new"))
with open(os.path.join(mdr, "new", "1784000001.M1.test"), "w") as f:
    f.write("From: morgan@pseudodragonlair\nSubject: ask\nX-PDS-From-Bot: morgan\n"
            "X-PDS-To-Bot: langbot\nX-PDS-Channel: telegram/wwfbi\n"
            "X-PDS-TG-Chat: -100999\n\nthe question\n")
text = pm.compose_delivery(pm.read_unseen(mdr), "now")
check("compose: telegram message carries its reply recipe (bot + chat in the path)",
      "tg-langbot--100999-" in text and ".reply" in text)

# --- mark_seen / settle from both dirs --------------------------------------------------------
pm.mark_seen([p for p, _ in msgs], md)
check("mark_seen: everything to cur/ with S (from new/ AND from cur-unread)",
      os.listdir(os.path.join(md, "new")) == []
      and sorted(os.listdir(os.path.join(md, "cur"))) ==
      sorted(["1784000009.M9.test:2,S", "1784000008.M8.test:2,S", "1784000000.M0.test:2,S"]))

md = mkdirs()
mkmail(md, "arges", "hold me", "x\n")
pm.settle(pm.unseen_paths(md), md)
check("settle: new/ empties, cur gets flagless copy (still unseen)",
      os.listdir(os.path.join(md, "new")) == []
      and os.listdir(os.path.join(md, "cur")) == ["1784000000.M0.test:2,"]
      and len(pm.read_unseen(md)) == 1)

# --- rfc822_to_inbox + relay_to_inbox (the receiving half) ------------------------------------
mdx = mkdirs()
os.makedirs(os.path.join(mdx, "new"))
with open(os.path.join(mdx, "new", "1784665104.M9.test"), "w") as f:
    f.write("From: langdon_symbologist@pseudodragonlair\nSubject:\n Add channel foo (Spanish)\n"
            "Date: Tue, 21 Jul 2026 16:18:24 -0400\nX-PDS-From-Bot: langdon_symbologist\n"
            "X-PDS-To-Bot: keyhoe\nX-PDS-Channel: bmail\n\nHi Keyhoe - another channel.\n")
msg1 = pm.read_unseen(mdx)[0][1]
inbox_text = pm.rfc822_to_inbox(msg1)
check("rfc822_to_inbox: swarm envelope + folded subject unfolded",
      "from: langdon_symbologist" in inbox_text and "to: keyhoe" in inbox_text
      and "subject: Add channel foo (Spanish)" in inbox_text
      and "channel: bmail" in inbox_text and "---\nHi Keyhoe" in inbox_text)

inbox = mkdirs()
done = pm.relay_to_inbox("keyhoe", pm.read_unseen(mdx), inbox_dir=inbox)
files = os.listdir(inbox)
check("relay_to_inbox: one .msg written, named __from-<sender>",
      len(done) == 1 and len(files) == 1 and "__from-langdon_symbologist.msg" in files[0])
check("relay_to_inbox: content is the reconstructed envelope",
      "to: keyhoe" in open(os.path.join(inbox, files[0])).read())
check("relay_to_inbox: missing inbox -> nothing relayed (mail left to retry)",
      pm.relay_to_inbox("keyhoe", pm.read_unseen(mdx), inbox_dir="/no/such/inbox") == [])

# --- run_once: the lane split (deliver injects, manual RELAYS to inbox) ------------------------
import pwd as _pwd
ME = _pwd.getpwuid(os.getuid()).pw_name
d = mkdirs()
reg = os.path.join(d, "bots.tsv")
with open(reg, "w") as f:
    f.write(f"postbot\trole\t{ME}\tcore\tbrains/postbot\tuniversal\tlair\n")
check("maildir_for: resolves via registry user's passwd home",
      pm.maildir_for("postbot", reg) == os.path.join(_pwd.getpwuid(os.getuid()).pw_dir, "Maildir"))

sent = []
relayed_calls = []
md2 = mkdirs()
inbox2 = mkdirs()
real_maildir_for = pm.maildir_for
pm.maildir_for = lambda b, r=None: md2
pol2 = os.path.join(d, "pol2.tsv")


def fake_relay(bot, msgs, registry=None):
    """Record + actually relay into inbox2, returning the relayed paths (like the real one)."""
    relayed_calls.append([m["Subject"] for _, m in msgs])
    return pm.relay_to_inbox(bot, msgs, inbox_dir=inbox2)


mkmail(md2, "morgan", "area 52", "summarize the video\n", channel="telegram/wwfbi")
mkmail(md2, "arges", "fleet note", "bot mail waits\n", channel="bmail")
pm.set_policy("postbot", "telegram", "deliver", pol2)

st, detail = pm.run_once("postbot", reg, pol2,
                         send=lambda b, t, r=None: sent.append(t) or (True, "ok"),
                         relay=fake_relay)
check("run_once: telegram lane injected, bmail lane relayed to inbox",
      st == "delivered" and "1 message(s) (+1 relayed)" in detail
      and len(sent) == 1 and "summarize the video" in sent[0] and "bot mail waits" not in sent[0]
      and relayed_calls == [["fleet note"]]
      and any("__from-arges.msg" in x for x in os.listdir(inbox2)))
check("run_once: both marked seen — maildir new/ empty, nothing unseen left",
      os.listdir(os.path.join(md2, "new")) == [] and pm.read_unseen(md2) == [])

# a pure manual bot: everything relays, status 'relayed', nothing injected
mkmail(md2, "arges", "second note", "more bot mail\n", channel="bmail")
st, detail = pm.run_once("postbot", reg, pol2,
                         send=lambda b, t, r=None: (True, "ok"), relay=fake_relay)
check("run_once: manual-only visit -> relayed, no injection",
      st == "relayed" and "1 manual-lane -> inbox/" in detail)

# relay fails (no inbox) -> mail settles unseen, retries; status manual
mkmail(md2, "arges", "third note", "held\n", channel="bmail")
st, detail = pm.run_once("postbot", reg, pol2,
                         send=lambda b, t, r=None: (True, "ok"),
                         relay=lambda b, m, registry=None: [])
check("run_once: relay fails -> held unseen, retries next visit",
      st == "manual" and "no inbox" in detail and len(pm.read_unseen(md2)) == 1)

mkmail(md2, "morgan", "again", "second ask\n", channel="telegram/wwfbi")
st, _ = pm.run_once("postbot", reg, pol2,
                    send=lambda b, t, r=None: (False, "bot held"), relay=fake_relay)
check("run_once: failed send leaves deliver-lane mail unseen (nothing lost)",
      st == "failed" and any(m["Subject"] == "again" for _, m in pm.read_unseen(md2)))

# --- flock ------------------------------------------------------------------------------------
lk = open(os.path.join(md2, ".postman.lock"), "w")
fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
st, _ = pm.run_once("postbot", reg, pol2, send=lambda b, t, r=None: (True, "ok"), relay=fake_relay)
check("run_once: held flock -> busy, no double delivery", st == "busy")
fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
pm.maildir_for = real_maildir_for

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    shutil.rmtree(t, ignore_errors=True)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
