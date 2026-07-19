#!/usr/bin/env python3
"""Hermetic tests for pds-dream-gate (dreamtime's activity gate). Tempdir brains with
fake session jsonls; state path passed explicitly. No live system touched.

Run: python3 tests/test_dream_gate.py
"""
import os
import shutil
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
dg = SourceFileLoader("pds_dream_gate", os.path.join(LIBEXEC, "pds-dream-gate")).load_module()

_fails, _tmp = [], []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def mkbrain(jsonl_bytes=0, name="s1.jsonl"):
    b = tempfile.mkdtemp(); _tmp.append(b)
    d = os.path.join(b, ".claude", "projects", "-enc-")
    os.makedirs(d)
    if jsonl_bytes:
        with open(os.path.join(d, name), "w") as f:
            f.write("x" * jsonl_bytes)
    return b


def grow(brain, more, name="s1.jsonl"):
    p = os.path.join(brain, ".claude", "projects", "-enc-", name)
    with open(p, "a") as f:
        f.write("y" * more)
    os.utime(p, (time.time() + 5, time.time() + 5))


swarm = tempfile.mkdtemp(); _tmp.append(swarm)

# no session at all -> zero growth
b = mkbrain(0)
check("no jsonl -> growth 0", dg.growth_since_mark("bot", b, swarm) == 0)

# first dream: no mark on record -> full size counts (gate open for a lived-in session)
b = mkbrain(200000)
check("no mark -> whole newest jsonl counts", dg.growth_since_mark("bot", b, swarm) == 200000)

# record, then idle -> growth 0; then grow -> delta only
dg.record("bot", b, swarm)
check("after record: growth 0 (quiet bot skips)", dg.growth_since_mark("bot", b, swarm) == 0)
grow(b, 4000)
check("small growth measured as delta", dg.growth_since_mark("bot", b, swarm) == 4000)
grow(b, 200000)
check("big growth crosses any sane threshold", dg.growth_since_mark("bot", b, swarm) == 204000)

# a NEW session file (restart/new thread) counts in full
dg.record("bot", b, swarm)
grow(b, 999, name="s2.jsonl")  # creates the file fresh
check("new session file counts whole", dg.growth_since_mark("bot", b, swarm) == 999)

# state survives round trips
dg.record("bot2", b, swarm)
p, s = dg.read_mark("bot2", swarm)
check("mark records newest path + size", p.endswith("s2.jsonl") and s == 999)

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    shutil.rmtree(t, ignore_errors=True)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
