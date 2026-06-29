#!/usr/bin/env python3
"""Regression test for the voice-capture hang: nexus-voice could not SCAN a bot's
owner-only .claude/ subtree.

The inject path (sudo -u <bot> tmux) worked, so the bot answered in its pane — but
the capture path scanned the bot's project dir DIRECTLY as the nexus user, hit
EACCES, crash-looped the tailer, and never fed the VoiceCapture. Every voice turn
then timed out with '<Bot> is taking too long to answer' despite a real reply.

The fix routes the directory scan + size through scan_sessions (cross-user via the
scoped pds-ls-sessions lister, mirroring the existing cross-user file read). This
pins the parsing, the newest-pick, the fast-path scan, and the VoiceCapture
assembly that turns jsonl events into spoken text — without a live ngircd/tmux/sudo.

Run:  python3 tests/test_voice_tail.py
"""
import asyncio
import os
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
nv = SourceFileLoader("pds_nexus_voice", os.path.join(ROOT, "libexec", "pds-nexus-voice")).load_module()

_FAILS = []


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


# --- _parse_session_listing: tolerant parse of the wrapper's output ---
listing = "\n".join([
    "1782640443 1162962 /var/lib/pseudodragonswarm/brains/personal/jane_assistant/.claude/projects/enc/aaa.jsonl",
    "1779954946 8451 /var/lib/pseudodragonswarm/brains/personal/jane_assistant/.claude/projects/enc/bbb.jsonl",
    "garbage line that should be skipped",
    "notanumber 5 /tmp/x.jsonl",
])
parsed = nv._parse_session_listing(listing)
check("parse keeps the two valid lines, drops the junk", len(parsed) == 2)
check("parse yields (float, int, Path)",
      isinstance(parsed[0][0], float) and isinstance(parsed[0][1], int) and isinstance(parsed[0][2], Path))
newest = max(parsed, key=lambda t: t[0])
check("newest-by-mtime picks the largest mtime", newest[2].name == "aaa.jsonl")


# --- scan_sessions fast path: a readable dir is scanned directly (no sudo) ---
class FakeBot:
    def __init__(self, proj, user):
        self.project_dir = proj
        self.user = user
        self.name = "test"


with tempfile.TemporaryDirectory() as d:
    proj = Path(d)
    old = proj / "old.jsonl"
    new = proj / "new.jsonl"
    old.write_text('{"type":"x"}\n')
    new.write_text('{"type":"y"}\n')
    os.utime(old, (1000, 1000))
    os.utime(new, (2000, 2000))
    (proj / "ignore.txt").write_text("nope")
    bot = FakeBot(proj, os.environ.get("USER") or "nobody")
    sessions = asyncio.run(nv.scan_sessions(bot))
    check("scan_sessions returns only *.jsonl (2 of 3 files)", len(sessions) == 2)
    _m, _sz, latest = max(sessions, key=lambda t: t[0])
    check("scan_sessions fast path picks the newest jsonl", latest.name == "new.jsonl")
    sizes = {p.name: sz for (_mt, sz, p) in sessions}
    check("scan_sessions reports real byte sizes", sizes["new.jsonl"] == new.stat().st_size)


# --- VoiceCapture assembly: text up to & including the first end_turn is the reply ---
def bare_bot():
    b = nv.Bot.__new__(nv.Bot)
    b.name = "jane"
    b.voice_capture = nv.VoiceCapture()
    return b


b = bare_bot()
cap = b.voice_capture
# a tool-only message (no text) must NOT end the turn or add anything
nv.process_event(b, {"type": "assistant", "message": {
    "id": "m0", "stop_reason": None,
    "content": [{"type": "tool_use", "name": "Read", "input": {}}]}})
check("tool-only message adds no spoken text", cap.full == [] and cap.ended_mid is None)
# the answer, ending the turn
nv.process_event(b, {"type": "assistant", "message": {
    "id": "m1", "stop_reason": "end_turn",
    "content": [{"type": "text", "text": "Your calendar is clear today, Steve."}]}})
check("end_turn message marks the turn ended", cap.ended_mid == "m1")
check("the answer text is captured", cap.joined_full() == "Your calendar is clear today, Steve.")
# a LATER, separate message (e.g. a 'noted' ack) is excluded
nv.process_event(b, {"type": "assistant", "message": {
    "id": "m2", "stop_reason": "end_turn",
    "content": [{"type": "text", "text": "Noted."}]}})
check("a message after the ended one is flagged as 'later' (not spoken)", cap.saw_later is True)
check("the spoken reply still excludes the later message",
      cap.joined_full() == "Your calendar is clear today, Steve.")


# --- _consume: read new jsonl lines from a file and feed the capture ---
with tempfile.TemporaryDirectory() as d:
    sess = Path(d) / "live.jsonl"
    sess.write_text(
        '{"type":"assistant","message":{"id":"t0","stop_reason":null,'
        '"content":[{"type":"tool_use","name":"Read","input":{}}]}}\n'
        '{"type":"assistant","message":{"id":"t1","stop_reason":"end_turn",'
        '"content":[{"type":"text","text":"Three events on Thursday, Steve."}]}}\n'
    )
    cb = FakeBot(Path(d), os.environ.get("USER") or "nobody")
    cb.voice_capture = nv.VoiceCapture()
    newpos = asyncio.run(nv._consume(cb, sess, 0))
    check("_consume advances pos to EOF after whole lines", newpos == sess.stat().st_size)
    check("_consume captured the spoken answer",
          cb.voice_capture.joined_full() == "Three events on Thursday, Steve.")
    check("_consume marked the turn ended", cb.voice_capture.ended_mid == "t1")
    # a half-written trailing line (no newline) is NOT consumed until complete
    with open(sess, "a") as f:
        f.write('{"type":"assistant","message":{"id":"t2"')   # partial, no \n
    pos2 = asyncio.run(nv._consume(cb, sess, newpos))
    check("_consume leaves a partial trailing line for next poll", pos2 == newpos)


# --- API contract: pds-session-ask imports pds-nexus-voice as a library and calls
#     these names. The per-turn refactor (2026-06-28) renamed the capture API; this
#     pins the surface so removing/renaming it again can't silently break every
#     continuous-bot dispatch (pds-session-ask -> pds-anvil / pds-nexus-irc desk). ---
for sym in ("Bot", "VoiceCapture", "ensure_awake", "tmux_send_text", "encode_cwd",
            "scan_sessions", "snapshot_eof", "tail_forward", "BOTS_TSV", "VOICE_FLUSH_GAP"):
    check("pds-nexus-voice exports %s (pds-session-ask depends on it)" % sym, hasattr(nv, sym))


if _FAILS:
    print("\n%d FAILED" % len(_FAILS))
    sys.exit(1)
print("\nall voice-tail tests passed")
