#!/usr/bin/env python3
"""Hermetic tests for pds-usage (swarm token monitor). Builds a temp SWARM_ROOT with fake
bot session jsonls at known timestamps; asserts window aggregation. No live system.

Run: python3 tests/test_usage.py
"""
import json
import os
import shutil
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
u = SourceFileLoader("pds_usage", os.path.join(LIBEXEC, "pds-usage")).load_module()

_fails, _tmp = [], []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(epoch))


def write_session(root, group, bot, events):
    """events = [(epoch, in, out, cwrite, cread)]. Writes a jsonl + a couple of non-usage lines."""
    d = os.path.join(root, "brains", group, bot, ".claude", "projects", "-enc-")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "s.jsonl")
    with open(p, "w") as f:
        f.write(json.dumps({"type": "user", "message": {"role": "user"}}) + "\n")
        for ep, i, o, cw, cr in events:
            f.write(json.dumps({"type": "assistant", "timestamp": iso(ep), "message": {"usage": {
                "input_tokens": i, "output_tokens": o,
                "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr}}}) + "\n")
    return p


now = time.time()
root = tempfile.mkdtemp(); _tmp.append(root)
# hephaestus: one turn 1h ago (in all windows), one 2 days ago (24h excludes, 7d includes)
write_session(root, "sysadmins", "hephaestus", [
    (now - 3600,   100, 200, 50, 1000),     # recent
    (now - 2*86400, 10,  20,  5,  100),     # 2 days ago
])
# keyhoe: one turn 10h ago (excluded from 5h, in 24h + 7d)
write_session(root, "researchers", "keyhoe", [(now - 10*3600, 1, 2, 3, 4)])
# an ancient session (> 7d) whose FILE is old -> excluded entirely by mtime
old = write_session(root, "gpps", "ancient", [(now - 30*86400, 999, 999, 999, 999)])
os.utime(old, (now - 30*86400, now - 30*86400))

agg = u.collect(root, now)

# --- window membership ---
h5 = agg["5h"]["bots"]
check("5h: hephaestus present (1h-ago turn), keyhoe absent (10h ago)",
      "hephaestus" in h5 and "keyhoe" not in h5)
check("5h: hephaestus grand = 100+200+50+1000 = 1350",
      u._grand(h5["hephaestus"]) == 1350 and h5["hephaestus"]["turns"] == 1)

h24 = agg["24h"]["bots"]
check("24h: both hephaestus + keyhoe, still not the 2-day-old turn",
      "hephaestus" in h24 and "keyhoe" in h24 and h24["hephaestus"]["turns"] == 1)
check("24h total grand = 1350 (heph) + 10 (keyhoe:1+2+3+4)",
      u._grand(agg["24h"]["total"]) == 1360)

d7 = agg["7d"]["bots"]
check("7d: hephaestus has BOTH turns (recent + 2-day-old)", d7["hephaestus"]["turns"] == 2)
check("7d: hephaestus grand = 1350 + 135", u._grand(d7["hephaestus"]) == 1485)

# --- ancient file excluded by mtime (never parsed) ---
check("ancient (>7d file mtime) excluded from every window", "ancient" not in d7)

# --- component sums ---
check("7d total input = 100+10 (heph) + 1 (keyhoe) = 111",
      agg["7d"]["total"]["input"] == 111)

# --- session_files mtime filter ---
sf = dict((b, p) for b, p in u.session_files(root, now))
check("session_files: recent bots included, ancient excluded",
      "hephaestus" in sf and "keyhoe" in sf and "ancient" not in sf)

# --- iso parse round-trips ---
check("iso->epoch parse is within 1s", abs(u._iso_to_epoch(iso(now)) - int(now)) <= 1)

# --- --json CLI smoke (monkeypatch the module's SWARM_ROOT — it's read at import) ---
import io
import contextlib
u.SWARM_ROOT = root
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = u.main(["--json"])
out = json.loads(buf.getvalue())
check("--json emits all windows with grand totals", rc == 0 and set(out) == {"5h", "24h", "7d"}
      and out["7d"]["grand"] == 1485 + 10)

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    shutil.rmtree(t, ignore_errors=True)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
