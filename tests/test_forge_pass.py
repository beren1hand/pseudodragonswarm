#!/usr/bin/env python3
"""Unit test for the IRC server-password (PASS) registration in pds-forge's Conn.

The worker IRC bus is password-protected (reachable over Tailscale), while the artificer bus is
loopback-only and password-free. Both reuse the same Conn, which decides per-process from the
PDS_IRC_PASS env var. This pins the RFC-2812 ordering (PASS before NICK/USER) and the
present/absent behaviour without needing a live ngircd.

Run:  python3 tests/test_forge_pass.py
"""
import os
import sys
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
forge = SourceFileLoader("pds_forge", os.path.join(ROOT, "libexec", "pds-forge")).load_module()

_FAILS = []


def check(name, cond):
    print(("ok  " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


def reg_for(nick, pw):
    # Build the payload without opening a socket (Conn.__init__ connects).
    c = forge.Conn.__new__(forge.Conn)
    c.nick = nick
    old = os.environ.get("PDS_IRC_PASS")
    try:
        if pw is None:
            os.environ.pop("PDS_IRC_PASS", None)
        else:
            os.environ["PDS_IRC_PASS"] = pw
        return c._reg_payload()
    finally:
        if old is None:
            os.environ.pop("PDS_IRC_PASS", None)
        else:
            os.environ["PDS_IRC_PASS"] = old


# --- no password (artificer bus) ---
p = reg_for("desk", None)
check("no PDS_IRC_PASS -> no PASS line", "PASS " not in p)
check("...still sends NICK", "NICK desk\r\n" in p)
check("...still sends USER", "USER desk 0 * :desk\r\n" in p)

# --- empty/whitespace password is treated as unset ---
check("empty PDS_IRC_PASS -> no PASS line", "PASS " not in reg_for("desk", ""))
check("whitespace PDS_IRC_PASS -> no PASS line", "PASS " not in reg_for("desk", "   "))

# --- password set (worker bus) ---
p = reg_for("swanson", "s3cr3t-pw")
check("PDS_IRC_PASS -> PASS line present", "PASS s3cr3t-pw\r\n" in p)
check("PASS precedes NICK (RFC 2812)", p.index("PASS ") < p.index("NICK "))
check("password is stripped of surrounding whitespace", reg_for("x", "  pw  ").startswith("PASS pw\r\n"))

if _FAILS:
    print("\n%d FAILED" % len(_FAILS))
    sys.exit(1)
print("\nall forge PASS tests passed")
