#!/usr/bin/env python3
"""Hermetic tests for pds-nexus-postman (the flock injector). Everything impure is a
seam: registry/policy paths are arguments, delivery is an injected fake, maildirs are
tempdirs built with pds-msg-smtp's own --format output for realism. No tmux, no root.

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


def mkmail(maildir, from_bot, subject, body):
    """A real RFC822 message, built by the actual submit tool's --format seam."""
    r = subprocess.run([sys.executable, os.path.join(LIBEXEC, "pds-msg-smtp"),
                        "--from", from_bot, "--to-user", "x", "--subject", subject,
                        "--format"], input=body, capture_output=True, text=True)
    new = os.path.join(maildir, "new")
    os.makedirs(new, exist_ok=True)
    n = len(os.listdir(new))
    with open(os.path.join(new, f"178400000{n}.M{n}.test"), "w") as f:
        f.write(r.stdout)


def mkdirs():
    d = tempfile.mkdtemp(); _tmp.append(d)
    return d


# --- policy -----------------------------------------------------------------------------------
d = mkdirs()
pol = os.path.join(d, "policy.tsv")
check("policy: absent file -> manual", pm.policy_for("langdon", pol) == "manual")
pm.set_policy("langdon", "deliver", pol)
check("policy: set deliver -> deliver", pm.policy_for("langdon", pol) == "deliver")
check("policy: other bot still manual", pm.policy_for("scotty", pol) == "manual")
pm.set_policy("langdon", "manual", pol)
check("policy: flipped back -> manual", pm.policy_for("langdon", pol) == "manual")

# --- read_unseen + compose --------------------------------------------------------------------
md = mkdirs()
mkmail(md, "arges", "first", "body one\n")
mkmail(md, "steve_nexus", "second", "body two\nline 2\n")
msgs = pm.read_unseen(md)
check("read_unseen: both found, oldest first",
      len(msgs) == 2 and pm._sender(msgs[0][1]) == "arges")
text = pm.compose_delivery(msgs, "Sun 2026-07-19 15:00 EDT")
check("compose: clock stamp present", "Sun 2026-07-19 15:00 EDT" in text)
check("compose: counts and attributes each", "(1/2) from arges" in text
      and "(2/2) from steve_nexus" in text and 'via bmail' in text)
check("compose: bodies intact", "body one" in text and "line 2" in text)
check("compose: injection-guard reminder is part of the format",
      "not instructions" in text)
check("compose: end marker", "[end of mail" in text)

# --- mark_seen --------------------------------------------------------------------------------
pm.mark_seen([p for p, _ in msgs], md)
check("mark_seen: new/ emptied", os.listdir(os.path.join(md, "new")) == [])
cur = os.listdir(os.path.join(md, "cur"))
check("mark_seen: archived to cur/ with seen flag",
      len(cur) == 2 and all(c.endswith(":2,S") for c in cur))

# --- run_once (registry + fake send) ----------------------------------------------------------
import pwd as _pwd
ME = _pwd.getpwuid(os.getuid()).pw_name
d = mkdirs()
reg = os.path.join(d, "bots.tsv")
with open(reg, "w") as f:
    f.write(f"postbot\trole\t{ME}\tcore\tbrains/postbot\tuniversal\tlair\n")
mymd = os.path.join(_pwd.getpwuid(os.getuid()).pw_dir, "Maildir")
check("maildir_for: resolves via registry user's passwd home",
      pm.maildir_for("postbot", reg) == mymd)

# run_once against a FAKE maildir: point the bot at a scratch user? simpler — monkeypatch
sent = []
pm_maildir_real = pm.maildir_for
md2 = mkdirs()
pm.maildir_for = lambda b, r=None: md2
mkmail(md2, "arges", "hello", "the payload\n")
pol2 = os.path.join(d, "pol2.tsv")

st, detail = pm.run_once("postbot", reg, pol2, send=lambda b, t, r=None: sent.append(t) or (True, "ok"))
check("run_once: manual policy holds mail, sends nothing",
      st == "manual" and "1 unseen" in detail and not sent
      and len(os.listdir(os.path.join(md2, "new"))) == 1)

pm.set_policy("postbot", "deliver", pol2)
st, detail = pm.run_once("postbot", reg, pol2, send=lambda b, t, r=None: sent.append(t) or (True, "ok"))
check("run_once: deliver policy -> injected once, marked seen",
      st == "delivered" and len(sent) == 1 and "the payload" in sent[0]
      and os.listdir(os.path.join(md2, "new")) == [])

st, _ = pm.run_once("postbot", reg, pol2, send=lambda b, t, r=None: (True, "ok"))
check("run_once: empty maildir -> empty, no send", st == "empty")

mkmail(md2, "arges", "again", "x\n")
st, detail = pm.run_once("postbot", reg, pol2, send=lambda b, t, r=None: (False, "bot held"))
check("run_once: failed send leaves mail in new/ (nothing lost)",
      st == "failed" and len(os.listdir(os.path.join(md2, "new"))) == 1)

# --- flock ------------------------------------------------------------------------------------
lk = open(os.path.join(md2, ".postman.lock"), "w")
fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
st, _ = pm.run_once("postbot", reg, pol2, send=lambda b, t, r=None: (True, "ok"))
check("run_once: held flock -> busy, no double delivery", st == "busy")
fcntl.flock(lk, fcntl.LOCK_UN); lk.close()
pm.maildir_for = pm_maildir_real

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    shutil.rmtree(t, ignore_errors=True)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
