#!/usr/bin/env python3
"""Hermetic tests for pds-nexus-console — the pure routing + the log round-trip.

No live sessions, no sudo, no server: we import the console as a module (it doesn't start anything
at import) and exercise `route()`, then confirm the dispatch line it would write is parsed back by
the reader (pds-nexus-web.parse_line) as a 'tag' aimed at the right seats. That closes the loop:
what the console writes is what the transcript shows.

Run: python3 tests/test_nexus_console.py
"""
import os
import sys
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
console = SourceFileLoader("pds_nexus_console", os.path.join(LIBEXEC, "pds-nexus-console")).load_module()
web = SourceFileLoader("pds_nexus_web", os.path.join(LIBEXEC, "pds-nexus-web")).load_module()

SEATS = ["swanson", "autoneblo"]
_fails = []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def dispatch_line(targets, task):
    """Reproduce the exact line Room.dispatch appends to the log."""
    return "Steve -> %s: %s" % (", ".join("@" + t for t in targets), task)


# --- route(): the console's operator-line resolver -------------------------------------------
t, task = console.route("Run the five-bridge trace and fill the table.", SEATS)
check("no @mention routes to the WHOLE room", t == SEATS and task.startswith("Run the five-bridge"))

t, task = console.route("@swanson pull the WWTD citers", SEATS)
check("explicit @swanson -> just swanson", t == ["swanson"] and task == "pull the WWTD citers")

t, task = console.route("@swanson @autoneblo tag-team the depth grade", SEATS)
check("two @mentions -> both, in order", t == ["swanson", "autoneblo"])

t, task = console.route("@everyone status?", SEATS)
check("@everyone -> whole room", set(t) == set(SEATS) and task == "status?")

t, task = console.route("@nobody hi", SEATS)
check("a non-seat @mention is dropped -> falls back to whole room", t == SEATS)

t, task = console.route("   ", SEATS)
check("blank -> no targets, no task", t == [] and task == "")

t, task = console.route("", SEATS)
check("empty -> no targets, no task", t == [] and task == "")


# --- the log round-trip: what the console writes, the reader parses -----------------------------
line = dispatch_line(["swanson", "autoneblo"], "fill the table")
d = web.parse_line(line)
check("dispatch line parses as a 'tag'", d["kind"] == "tag")
check("tag speaker is the operator", d["speaker"] == "Steve")
check("tag targets carry both seats", "@swanson" in d["targets"] and "@autoneblo" in d["targets"])
check("tag text is the task", d["text"] == "fill the table")

d = web.parse_line("swanson: Here is the depth-weighted bridge map.")
check("a seat reply parses as a 'msg'", d["kind"] == "msg" and d["speaker"] == "swanson")

d = web.parse_line("== console opened — seats: swanson, autoneblo ==")
check("the open marker parses as 'system'", d["kind"] == "system")


print()
if _fails:
    print("FAILED: %d" % len(_fails))
    sys.exit(1)
print("all console tests passed")
