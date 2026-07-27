#!/usr/bin/env python3
"""Hermetic tests for pds-dream-gate (dreamtime's activity gate). Builds tempdir brains with
realistic session jsonls (genuine prompts, [dreamtime] prompts, tool_results, assistant lines)
and asserts the gate counts only GENUINE external engagement.

Regression under test: the 2026-07-25/26 self-perpetuating-dream bug. The v1 gate measured raw
transcript GROWTH in bytes, but a dream's own recollection (reading garden/celebrations, writing
notes) writes hundreds of KB into the same transcript — so every dream re-opened the next night's
gate. The v2 gate counts genuine external turns instead; a pure-dream night reads zero. No live
system touched.

Run: python3 tests/test_dream_gate.py
"""
import json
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


# --- jsonl line builders (shapes mirror Claude Code transcripts) ---
def user_prompt(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}})


def dream_prompt():
    return json.dumps({"type": "user", "message": {"role": "user",
            "content": "[time: Sun 2026-07-26 23:15 EDT] [dreamtime] This hour is yours ..."}})


def tool_result(payload="x" * 5000):
    return json.dumps({"type": "user", "message": {"role": "user",
            "content": [{"type": "tool_result", "content": payload}]}})


def assistant(text="ok"):
    return json.dumps({"type": "assistant", "message": {"role": "assistant",
            "content": [{"type": "text", "text": text}]}})


def mkbrain(name=None, lines=None):
    b = tempfile.mkdtemp(); _tmp.append(b)
    d = os.path.join(b, ".claude", "projects", "-enc-")
    os.makedirs(d)
    if name is not None and lines is not None:
        write_lines(b, name, lines)
    return b


def write_lines(brain, name, lines, mtime_bump=0):
    p = os.path.join(brain, ".claude", "projects", "-enc-", name)
    with open(p, "w") as f:
        for ln in lines:
            f.write(ln + "\n")
    if mtime_bump:
        os.utime(p, (time.time() + mtime_bump, time.time() + mtime_bump))
    return p


def append_lines(brain, name, lines, mtime_bump=5):
    p = os.path.join(brain, ".claude", "projects", "-enc-", name)
    with open(p, "a") as f:
        for ln in lines:
            f.write(ln + "\n")
    os.utime(p, (time.time() + mtime_bump, time.time() + mtime_bump))
    return p


def jsize(brain, name):
    return os.path.getsize(os.path.join(brain, ".claude", "projects", "-enc-", name))


swarm = tempfile.mkdtemp(); _tmp.append(swarm)
dg.SWARM_ROOT = swarm   # keep the CLI's default-swarm record/read off the LIVE state tree

# --- is_genuine_user_turn classifier ---
check("genuine: a plain typed prompt", dg.is_genuine_user_turn(user_prompt("fix the gate")))
check("genuine: rich turn carrying real text", dg.is_genuine_user_turn(json.dumps(
    {"type": "user", "message": {"role": "user",
     "content": [{"type": "text", "text": "here is a task"}]}})))
check("NOT genuine: a [dreamtime] prompt", not dg.is_genuine_user_turn(dream_prompt()))
check("NOT genuine: a tool_result envelope", not dg.is_genuine_user_turn(tool_result()))
check("NOT genuine: an assistant line", not dg.is_genuine_user_turn(assistant()))
check("NOT genuine: empty content", not dg.is_genuine_user_turn(user_prompt("   ")))
check("NOT genuine: unparseable fragment", not dg.is_genuine_user_turn('{"type":"user" partial'))

# --- no session at all -> zero ---
b = mkbrain()
check("no jsonl -> 0 genuine turns", dg.activity_since_mark("bot", b, swarm) == 0)

# --- first dream: no mark -> whole file scanned, genuine prompt found ---
b = mkbrain("s1.jsonl", [user_prompt("build me a thing"), assistant(), tool_result()])
check("no mark -> whole file counts genuine prompt(s)",
      dg.activity_since_mark("bot", b, swarm) == 1)

# baseline mark, then a PURE-DREAM night
dg.record("bot", b, swarm)
check("after record: 0 genuine turns (quiet)", dg.activity_since_mark("bot", b, swarm) == 0)

# THE REGRESSION: a whole dream's footprint (prompt + huge assistant response + many fat
# tool_results from reading garden/celebrations) = hundreds of KB of GROWTH, ZERO genuine turns.
# v1's byte-gate opened here; v2's turn-gate must stay shut.
append_lines(b, "s1.jsonl", [dream_prompt(), assistant("a long recollection " * 2000)]
             + [tool_result("g" * 20000) for _ in range(20)])
check("regression: dream footprint is hundreds of KB of growth", jsize(b, "s1.jsonl") > 400000)
check("regression: but 0 GENUINE turns -> gate stays shut (the 7/25-26 bug)",
      dg.activity_since_mark("bot", b, swarm) == 0)

# a REAL work turn since the mark -> counts
append_lines(b, "s1.jsonl", [user_prompt("Steve: also add a test")])
check("one genuine external prompt since mark -> counted",
      dg.activity_since_mark("bot", b, swarm) == 1)

# a NEW session file (restart/new thread) is scanned whole
dg.record("bot", b, swarm)
append_lines(b, "s2.jsonl", [user_prompt("fresh session, new work")], mtime_bump=10)
check("new session file counts its genuine turns whole",
      dg.activity_since_mark("bot", b, swarm) == 1)

# --- CLI exit-code contract the dispatcher relies on (uses default SWARM_ROOT=swarm) ---
b2 = mkbrain("s1.jsonl", [dream_prompt(), assistant(), tool_result()])
check("CLI check: only-dream night -> exit 1 (skip)", dg.main(["check", "botX", b2]) == 1)
b3 = mkbrain("s1.jsonl", [user_prompt("real work"), assistant()])
check("CLI check: real engagement -> exit 0 (dream)", dg.main(["check", "botY", b3]) == 0)
check("CLI record -> exit 0", dg.main(["record", "botY", b3]) == 0)
check("CLI bad args -> exit 2", dg.main(["wat", "botY", b3]) == 2)

# --- PDS_DREAM_MIN_TURNS is honored ---
dg.MIN_TURNS = 2
b4 = mkbrain("s1.jsonl", [user_prompt("one")])
check("MIN_TURNS=2: a single genuine turn -> still skip (exit 1)",
      dg.main(["check", "botZ", b4]) == 1)
b5 = mkbrain("s1.jsonl", [user_prompt("one"), assistant(), user_prompt("two")])
check("MIN_TURNS=2: two genuine turns -> dream (exit 0)",
      dg.main(["check", "botW", b5]) == 0)
dg.MIN_TURNS = 1

# --- state round-trips (format unchanged: path\tsize) ---
dg.record("bot2", b, swarm)
p, s = dg.read_mark("bot2", swarm)
check("mark records newest path + size", p.endswith("s2.jsonl") and isinstance(s, int) and s > 0)

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    shutil.rmtree(t, ignore_errors=True)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
