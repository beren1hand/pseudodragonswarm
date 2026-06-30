#!/usr/bin/env python3
"""Regression: the nexus desk must COALESCE a split kickoff so a '$N' budget isn't lost.

An IRC client splits a long PRIVMSG (~400 chars) into chunks. A round kickoff like
"… 10 rounds … $10" exceeds that, so the '$10' rides in a LATER chunk that used to arrive
after the round had already opened (default 1 lap) and got dropped — Steve asked for 10 laps
and silently got 1. The fix buffers a same-sender burst and dispatches it JOINED. This pins
that the join happens, the budget survives the split, and commands still act immediately.

Run:  python3 tests/test_coalesce.py
"""
import os
import sys
import threading
import time
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
nirc = SourceFileLoader("pds_nexus_irc", os.path.join(ROOT, "libexec", "pds-nexus-irc")).load_module()
anvil = SourceFileLoader("pds_anvil", os.path.join(ROOT, "libexec", "pds-anvil")).load_module()

_FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


def fresh_bridge():
    """A Bridge with only the coalesce machinery wired (skip __init__/disk), _handle_one captured."""
    b = nirc.Bridge.__new__(nirc.Bridge)
    b.state = threading.Lock()
    b._inbuf, b._inflush = {}, {}
    b._COALESCE_S = 0.25
    b._calls = []
    b._handle_one = lambda sender, text: b._calls.append((sender, text))
    return b


# --- a split kickoff is merged; the '$N' survives ---
b = fresh_bridge()
b.handle_line("steve", "work together on the project. I'm giving you a big budget. 10 rounds. plan it out and")  # chunk 1 (no $)
b.handle_line("steve", "produce preliminary results. ask for more when you run out. Thanks! $10")               # chunk 2 ($10)
time.sleep(0.4)  # > _COALESCE_S
check("split burst dispatched as ONE line", len(b._calls) == 1)
joined = b._calls[0][1] if b._calls else ""
check("the joined line carries the budget chunk", "$10" in joined)
lineup, laps, topic = anvil.route_lineup(joined, ["swanson", "autoneblo"])
check("route_lineup parses $10 -> 10 laps from the joined line (was 1)", laps == 10)
check("the topic survives intact (both chunks present)", "10 rounds" in topic and "preliminary results" in topic)

# --- a genuine second message (after the gap) is NOT merged into the first ---
b = fresh_bridge()
b.handle_line("steve", "first thought $3")
time.sleep(0.4)
b.handle_line("steve", "second, separate thought")
time.sleep(0.4)
check("two messages separated by the debounce gap dispatch separately", len(b._calls) == 2)

# --- a command flushes the pending topic first, then runs immediately (no debounce wait) ---
b = fresh_bridge()
b.handle_line("steve", "a topic still buffering")
b.handle_line("steve", "!safe")
time.sleep(0.05)  # well under _COALESCE_S — proves the command didn't wait
check("command flushes buffered topic first (order preserved)",
      len(b._calls) >= 2 and b._calls[0][1] == "a topic still buffering")
check("command itself dispatched immediately", any(c[1] == "!safe" for c in b._calls))

if _FAILS:
    print("\n%d FAILED" % len(_FAILS)); sys.exit(1)
print("\nall coalesce tests passed")
