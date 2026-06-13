"""Unit tests for pds-nexus-voice pure logic — the voice-capture state machine,
voice cleaning, and v2-convention routing derivation. No live bots needed.

stdlib unittest only (matches the suite — no pip). The dispatcher is a script
(no .py), so we load it via importlib after pointing SWARM_ROOT at a tmpdir.
"""
import os
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODPATH = HERE.parent / "libexec" / "pds-nexus-voice"

_TMP = tempfile.mkdtemp(prefix="nexusvoice-test-")
os.environ["SWARM_ROOT"] = _TMP
os.environ["PD_VOICE_STATE"] = os.path.join(_TMP, "vstate")

# The dispatcher is an extension-less script — load it by explicit loader.
nv = SourceFileLoader("pds_nexus_voice", str(MODPATH)).load_module()


def _assistant_evt(mid, text, stop_reason=None):
    return {"type": "assistant", "message": {
        "id": mid, "stop_reason": stop_reason,
        "content": [{"type": "text", "text": text}]}}


class EncodeCwd(unittest.TestCase):
    def test_matches_claude_encoding(self):
        self.assertEqual(
            nv.encode_cwd("/var/lib/pseudodragonswarm/brains/jane"),
            "-var-lib-pseudodragonswarm-brains-jane")

    def test_underscore_and_space_collapse(self):
        self.assertEqual(nv.encode_cwd("/a/b_c/d e"), "-a-b-c-d-e")


class Cleaning(unittest.TestCase):
    def test_should_drop(self):
        self.assertTrue(nv.should_drop("[silent] anything here"))
        self.assertTrue(nv.should_drop("noted"))
        self.assertTrue(nv.should_drop("Acknowledged."))
        self.assertFalse(nv.should_drop("Your meeting is at 3."))

    def test_strip_channel_prefix(self):
        self.assertEqual(nv.clean_for_voice("[Council:Steve] hello there"), "hello there")
        self.assertEqual(nv.clean_for_voice("plain answer"), "plain answer")

    def test_drops_silent_paragraph(self):
        self.assertEqual(
            nv.clean_for_voice("Real answer.\n\n[silent] internal note"),
            "Real answer.")


class BotDerivation(unittest.TestCase):
    def test_convention_fields(self):
        b = nv.Bot("jane", "jane", "jane", "calendar")
        self.assertEqual(b.tmux_socket, "pds-jane")
        self.assertEqual(b.tmux_pane, "jane:0.0")
        # project_dir = <root>/brains/jane/.claude/projects/<encoded-brain-cwd>,
        # derived from the module's configured SWARM_ROOT (a tmpdir under test).
        brain = nv.SWARM_ROOT / "brains" / "jane"
        expected = brain / ".claude" / "projects" / nv.encode_cwd(str(brain))
        self.assertEqual(b.project_dir, expected)
        self.assertTrue(str(b.project_dir).endswith("-brains-jane"))  # sanity


class CaptureStateMachine(unittest.TestCase):
    def test_preamble_then_answer_then_ack(self):
        b = nv.Bot("jane", "jane", "jane", "")
        b.voice_capture = nv.VoiceCapture()
        nv.process_event(b, _assistant_evt("m1", "Let me check.", stop_reason=None))
        nv.process_event(b, _assistant_evt("m1", "Your meeting is at 3.", stop_reason="end_turn"))
        self.assertEqual(b.voice_capture.ended_mid, "m1")
        self.assertFalse(b.voice_capture.saw_later)
        full = b.voice_capture.joined_full()
        self.assertIn("Let me check.", full)
        self.assertIn("Your meeting is at 3.", full)
        # a later message (ack / next turn) closes the answer and is excluded
        nv.process_event(b, _assistant_evt("m2", "No response requested", stop_reason="end_turn"))
        self.assertTrue(b.voice_capture.saw_later)
        self.assertNotIn("No response", b.voice_capture.joined_full())

    def test_ignores_non_assistant_and_toolonly(self):
        b = nv.Bot("jane", "jane", "jane", "")
        b.voice_capture = nv.VoiceCapture()
        nv.process_event(b, {"type": "user", "message": {"content": [{"type": "text", "text": "hi"}]}})
        nv.process_event(b, {"type": "assistant", "message": {
            "id": "m1", "content": [{"type": "tool_use", "name": "x"}]}})
        self.assertEqual(b.voice_capture.joined_full(), "")

    def test_no_capture_when_idle(self):
        b = nv.Bot("jane", "jane", "jane", "")
        b.voice_capture = None
        # must not raise, must not buffer
        nv.process_event(b, _assistant_evt("m1", "stray output", stop_reason="end_turn"))


class RosterLoad(unittest.TestCase):
    def test_derive_from_tsv(self):
        d = tempfile.mkdtemp(prefix="nexusvoice-roster-")
        state = Path(d)
        (state / "bots.tsv").write_text("jane\tassistant\tjane\tcore\n")
        (state / "voice.tsv").write_text("# name\tvoice\tlane\njane\tjane\tcalendar, todoist\n")
        old_bots, old_roster = nv.BOTS_TSV, nv.VOICE_ROSTER
        try:
            nv.BOTS_TSV = state / "bots.tsv"
            nv.VOICE_ROSTER = state / "voice.tsv"
            nv.BOTS.clear()
            nv.load_roster()
            self.assertIn("jane", nv.BOTS)
            self.assertEqual(nv.BOTS["jane"].voice_name, "jane")
            self.assertEqual(nv.BOTS["jane"].lane, "calendar, todoist")
            self.assertEqual(nv.BOTS["jane"].user, "jane")
        finally:
            nv.BOTS_TSV, nv.VOICE_ROSTER = old_bots, old_roster
            nv.BOTS.clear()


if __name__ == "__main__":
    unittest.main()
