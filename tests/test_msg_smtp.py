#!/usr/bin/env python3
"""Hermetic tests for pds-msg-smtp (the mail slot's client half). Exercises message
construction and the --format CLI seam — no SMTP connection, no postmaster needed.

Run: python3 tests/test_msg_smtp.py
"""
import os
import subprocess
import sys
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
TOOL = os.path.join(LIBEXEC, "pds-msg-smtp")
ms = SourceFileLoader("pds_msg_smtp", TOOL).load_module()

_fails = []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


# --- build_message ----------------------------------------------------------------------------
m = ms.build_message("langdon_symbologist", "hephaestus", "hephaestus",
                     "found a cipher", "t-42", "none", "the body\nline two\n")
check("addresses: from bot@domain, to user@localhost",
      m["From"] == "langdon_symbologist@pseudodragonlair" and m["To"] == "hephaestus@localhost")
check("subject preserved", m["Subject"] == "found a cipher")
check("swarm attribution headers present",
      m["X-PDS-From-Bot"] == "langdon_symbologist" and m["X-PDS-To-Bot"] == "hephaestus"
      and m["X-PDS-Channel"] == "bmail")
check("thread header carried", m["X-PDS-Thread"] == "t-42")
check("reply_to 'none' sentinel omitted", m["X-PDS-Reply-To"] is None)
check("body intact", m.get_content() == "the body\nline two\n")
check("date + message-id stamped (threading works later)",
      bool(m["Date"]) and bool(m["Message-ID"]))

m = ms.build_message("a", "b", "", "", "", "r-7", "x")
check("empty subject gets a placeholder", m["Subject"] == "(no subject)")
check("to-bot falls back to to-user", m["X-PDS-To-Bot"] == "b")
check("real reply_to carried", m["X-PDS-Reply-To"] == "r-7")

m = ms.build_message("steve", "langdon_symbologist", "langdon_symbologist",
                     "area 52", "", "none", "x", channel="telegram/wwfbi")
check("channel override carried (the bridge contract)",
      m["X-PDS-Channel"] == "telegram/wwfbi")

m = ms.build_message("morgan", "langdon_symbologist", "langdon_symbologist",
                     "area 52", "", "none", "x", channel="telegram/wwfbi",
                     extra_headers=["X-PDS-TG-Chat: -100123", "bad-no-colon", ": novalue"])
check("extra headers carried, malformed ones dropped",
      m["X-PDS-TG-Chat"] == "-100123" and m["bad-no-colon"] is None)

# --- the CLI --format seam (what pds_msg_write actually invokes, minus the send) --------------
r = subprocess.run([sys.executable, TOOL, "--from", "langdon_symbologist",
                    "--to-user", "hephaestus", "--to-bot", "hephaestus",
                    "--subject", "cli test", "--format"],
                   input="body via stdin\n", capture_output=True, text=True)
check("--format exits 0", r.returncode == 0)
check("--format emits a full RFC822 message",
      "Subject: cli test" in r.stdout and "body via stdin" in r.stdout
      and "X-PDS-Channel: bmail" in r.stdout)

r = subprocess.run([sys.executable, TOOL, "--to-user", "x", "--format"],
                   input="", capture_output=True, text=True)
check("missing --from is refused", r.returncode != 0)

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
