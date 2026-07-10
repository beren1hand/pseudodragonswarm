#!/usr/bin/env python3
"""Hermetic tests for pds-nexus-console — pure routing, the round-robin tag round-trip, and the
document path-traversal guard. No live sessions, no sudo, no server: import the console module (it
starts nothing at import) and exercise the pure functions.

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


# --- route(): the operator-line resolver (still used for @mention fallback) -------------------
t, task = console.route("Run the trace and fill the table.", SEATS)
check("no @mention -> whole room", t == SEATS and task.startswith("Run the trace"))
t, task = console.route("@swanson pull the WWTD citers", SEATS)
check("explicit @swanson -> just swanson", t == ["swanson"] and task == "pull the WWTD citers")
t, task = console.route("@everyone status?", SEATS)
check("@everyone -> whole room", set(t) == set(SEATS) and task == "status?")
t, task = console.route("   ", SEATS)
check("blank -> nothing", t == [] and task == "")


# --- the round-robin tag line round-trips through the reader parser ---------------------------
def tag_line(lineup, rounds, task):
    tag = ", ".join("@" + t for t in lineup) + ((" (×%d rounds)" % rounds) if rounds > 1 else "")
    return "Steve -> %s: %s" % (tag, task)

d = web.parse_line(tag_line(["autoneblo", "swanson"], 3, "trace bridge 4"))
check("round-robin tag parses as 'tag'", d["kind"] == "tag" and d["speaker"] == "Steve")
check("tag targets keep lineup ORDER + round count",
      d["targets"] == "@autoneblo, @swanson (×3 rounds)" and d["text"] == "trace bridge 4")
d = web.parse_line(tag_line(["swanson"], 1, "solo pass"))
check("single-round tag omits the round suffix", d["targets"] == "@swanson" and d["text"] == "solo pass")


# --- read_doc(): path-traversal guard (the security-critical bit) ----------------------------
for bad in ["../../etc/passwd", "/etc/passwd", "../../../root/.ssh/id_rsa",
            "drafts/../../../etc/hosts", "notes/secret.txt", "..%2f..%2fetc", ""]:
    check("guard rejects %r" % bad, console.read_doc(bad) is None)

# project_docs() must return a list even when the project tree is absent (e.g. on the Lair)
docs = console.project_docs()
check("project_docs() returns a list", isinstance(docs, list))


print()
if _fails:
    print("FAILED: %d" % len(_fails)); sys.exit(1)
print("all console tests passed")
