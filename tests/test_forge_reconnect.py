#!/usr/bin/env python3
"""Regression test for the bridge reconnect crash (dead file descriptor -> select() ValueError).

When ngircd restarts (now routine: the worker bus re-renders its config from 1Password on every
bounce), each Conn's reconnect can fail while the server is briefly down. The old code left
self.s pointing at the just-closed socket (fileno() == -1); select() rejects -1 with ValueError,
crashing the whole loop. The fix: connect() nulls self.s before reconnecting, and the loop screens
conns through alive() and revives dead ones. This pins both halves without a live ngircd.

Run:  python3 tests/test_forge_reconnect.py
"""
import os
import socket
import sys
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
forge = SourceFileLoader("pds_forge", os.path.join(ROOT, "libexec", "pds-forge")).load_module()

_FAILS = []


def check(name, cond):
    print(("ok  " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


def bare(nick):
    c = forge.Conn.__new__(forge.Conn)  # skip __init__ (it would connect)
    c.nick = nick
    c.s = None
    return c


# --- alive() screens the cases select() can't tolerate ---
c = bare("x")
check("alive() is False when s is None", c.alive() is False)

dead = socket.socket()
dead.close()
check("a closed socket really reports fileno() == -1", dead.fileno() == -1)
c.s = dead
check("alive() is False on a closed socket (fileno -1)", c.alive() is False)

a, b = socket.socketpair()
c.s = a
check("alive() is True on an open socket", c.alive() is True)
a.close()
b.close()

# --- connect() failure must leave s None, never a dead fd ---
# Grab-then-release a port so the connect is (almost certainly) refused.
probe = socket.socket()
probe.bind(("127.0.0.1", 0))
free_port = probe.getsockname()[1]
probe.close()

old_host, old_port = forge.HOST, forge.PORT
forge.HOST, forge.PORT = "127.0.0.1", free_port
c2 = bare("y")
stale = socket.socket()
stale.close()
c2.s = stale  # simulate a prior connection that was just closed
raised = False
try:
    c2.connect()
except OSError:
    raised = True
finally:
    forge.HOST, forge.PORT = old_host, old_port

check("connect() to a dead port raises (as before)", raised)
check("connect() failure nulls s (no dead fd left for select)", c2.s is None)
check("...so the failed conn is screened out by alive()", c2.alive() is False)

if _FAILS:
    print("\n%d FAILED" % len(_FAILS))
    sys.exit(1)
print("\nall forge reconnect tests passed")
