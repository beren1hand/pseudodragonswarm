#!/usr/bin/env python3
"""The web reader must parse the three shapes of a thread-log line, and serve only new lines
since a caller's pointer. If parse_line mislabels Steve's dispatch tag as a message (or drops
the router narration), the pretty view stops matching the IRC channel it mirrors.

Run:  python3 tests/test_nexus_web.py
"""
import os
import sys
import tempfile
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
web = SourceFileLoader("pds_nexus_web", os.path.join(ROOT, "libexec", "pds-nexus-web")).load_module()

_FAILS = []
def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


# --- the three line shapes ---
d = web.parse_line("swanson: autoNeblo's correction is load-bearing and I take it.")
check("a nick line -> kind=msg", d["kind"] == "msg")
check("  speaker is the bare nick", d["speaker"] == "swanson")
check("  text drops the 'nick: ' prefix", d["text"].startswith("autoNeblo's correction"))

d = web.parse_line("steve -> @swanson, @autoneblo: work together on the project. $10")
check("a dispatch line -> kind=tag", d["kind"] == "tag")
check("  tagger is the speaker", d["speaker"] == "steve")
check("  targets captured", d["targets"] == "@swanson, @autoneblo")
check("  the task (incl. $10) is the text", "$10" in d["text"] and d["text"].startswith("work together"))

d = web.parse_line("== anvil (IRC) opened — seats: swanson, autoneblo (mode: firey) ==")
check("router narration -> kind=system", d["kind"] == "system")
check("  system lines carry no speaker", d["speaker"] == "")

# a colon inside prose must NOT be mistaken for a speaker prefix (has spaces before the colon)
d = web.parse_line("== round 2 of 10: swanson leads ==")
check("a spaced pre-colon segment is NOT a speaker", d["kind"] == "system")

# --- read_messages serves only the tail past `since` ---
with tempfile.TemporaryDirectory() as tmp:
    tdir = os.path.join(tmp, "comms", "threads", "demo")
    os.makedirs(tdir)
    with open(os.path.join(tdir, "log"), "w") as f:
        f.write("swanson: one\n")
        f.write("steve -> @swanson: two\n")
        f.write("== system ==\n")
        f.write("autoneblo: three\n")
    web.THREADS_DIR = os.path.join(tmp, "comms", "threads")
    r = web.read_messages("demo", 0)
    check("read_messages total counts every line", r["total"] == 4)
    check("  from since=0 it returns all", len(r["messages"]) == 4)
    check("  indices are absolute", r["messages"][0]["i"] == 0 and r["messages"][3]["i"] == 3)
    r2 = web.read_messages("demo", 2)
    check("since=N returns only the tail", [m["i"] for m in r2["messages"]] == [2, 3])
    check("  and reports the same total (for the client's next pointer)", r2["total"] == 4)
    # thread-name sanitising: a traversal attempt collapses to a safe token, finds nothing
    r3 = web.read_messages("../../etc", 0)
    check("a path-traversal thread name is neutralised", r3["total"] == 0)

if _FAILS:
    print("\n%d FAILED" % len(_FAILS)); sys.exit(1)
print("\nall nexus-web tests passed")
