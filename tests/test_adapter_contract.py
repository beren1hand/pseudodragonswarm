#!/usr/bin/env python3
"""The 6-verb adapter contract — a documented interface test.

The nexus is the only custom software; its job is to make any AI CLI a citizen of
the Unix swarm by implementing a fixed task set. An adapter must provide six verbs:

    start_or_resume(session)   open/reattach a session for a bot
    ready()                    report the engine is reachable + authed
    deliver(turn)              hand a turn (system+prompt) to the engine
    capture()                  read back the engine's reply for that turn
    turn_complete()            signal the turn finished (reply captured or timeout)
    stop()                     tear the session down

This test (a) pins the canonical verb set, (b) checks a reference in-memory adapter
conforms, and (c) asserts the framework's REAL engine seam (lib/engine/<ENGINE>)
implements the deliver+capture core: read {"system","prompt"} JSON on stdin, write
the reply to stdout. The shape is enforced by lib/pdlib.sh::engine_generate and by
libexec/pds-bot-run::engine_reply — both pass that exact JSON and read stdout.

Heavier verbs (start/resume/stop session lifecycle) are documented expectations of
the live remote-control path (pds remote); they are asserted here as the
named contract, with the live wiring covered by the skip-by-default integration test.
"""
import json
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ADAPTER_VERBS = (
    "start_or_resume",
    "ready",
    "deliver",
    "capture",
    "turn_complete",
    "stop",
)


class ReferenceAdapter:
    """A minimal, in-memory adapter that conforms to the 6-verb contract. Serves as
    the executable spec a real engine adapter (claude/ollama/codex/gemini/aider) must
    satisfy. deliver+capture echo a canned reply; the lifecycle verbs flip state."""

    def __init__(self, replies):
        self._replies = list(replies)
        self._session = None
        self._pending = None
        self._captured = None
        self._closed = False

    def start_or_resume(self, session):
        self._session = session
        self._closed = False
        return session

    def ready(self):
        return self._session is not None and not self._closed

    def deliver(self, turn):
        assert self.ready(), "deliver before ready/start is a contract violation"
        self._pending = turn
        self._captured = self._replies.pop(0) if self._replies else "(silence)"
        return True

    def capture(self):
        return self._captured

    def turn_complete(self):
        done = self._pending is not None
        self._pending = None
        return done

    def stop(self):
        self._closed = True
        self._session = None
        return True


class TestAdapterContract(unittest.TestCase):
    def test_verb_set_is_exactly_six(self):
        self.assertEqual(len(ADAPTER_VERBS), 6)
        self.assertEqual(len(set(ADAPTER_VERBS)), 6, "verb names must be unique")

    def test_reference_adapter_implements_all_verbs(self):
        a = ReferenceAdapter(replies=["hello from the forge"])
        for verb in ADAPTER_VERBS:
            self.assertTrue(callable(getattr(a, verb, None)),
                            "reference adapter missing verb: %s" % verb)

    def test_lifecycle_order(self):
        a = ReferenceAdapter(replies=["r1", "r2"])
        self.assertFalse(a.ready(), "not ready before start")
        a.start_or_resume("arges@forge-1")
        self.assertTrue(a.ready())

        self.assertTrue(a.deliver({"system": "s", "prompt": "p1"}))
        self.assertEqual(a.capture(), "r1")
        self.assertTrue(a.turn_complete())

        self.assertTrue(a.deliver({"system": "s", "prompt": "p2"}))
        self.assertEqual(a.capture(), "r2")
        self.assertTrue(a.turn_complete())

        a.stop()
        self.assertFalse(a.ready(), "not ready after stop")

    def test_deliver_before_ready_raises(self):
        a = ReferenceAdapter(replies=["x"])
        with self.assertRaises(AssertionError):
            a.deliver({"system": "s", "prompt": "p"})


class TestRealEngineSeamShape(unittest.TestCase):
    """The deliver+capture core is concretely the engine seam: a script under
    lib/engine/<name> that reads {"system","prompt"} JSON on stdin and writes the
    reply to stdout. Assert the real adapters exist and obey that I/O shape."""

    ENGINE_DIR = os.path.join(REPO, "lib", "engine")

    def test_claude_and_ollama_adapters_present_and_executable(self):
        for eng in ("claude", "ollama"):
            p = os.path.join(self.ENGINE_DIR, eng)
            self.assertTrue(os.path.isfile(p), "missing engine adapter: %s" % p)
            self.assertTrue(os.access(p, os.X_OK), "engine adapter not executable: %s" % p)

    def test_adapters_read_stdin_json_contract(self):
        # Both adapters parse the SAME stdin JSON keys; grep their source for the seam.
        for eng in ("claude", "ollama"):
            with open(os.path.join(self.ENGINE_DIR, eng)) as f:
                src = f.read()
            self.assertIn('"system"', src, "%s must read the 'system' key" % eng)
            self.assertIn('"prompt"', src, "%s must read the 'prompt' key" % eng)

    def test_claude_adapter_degrades_to_a_capturable_line(self):
        # deliver+capture must ALWAYS return SOMETHING (graceful degradation) — never
        # empty silence, which would stall pds-forge's serial loop. We point the adapter
        # at a throwaway, empty CLAUDE_CONFIG_DIR so it is unauthenticated; whether
        # `claude` is installed or not, the adapter must emit one of its two documented
        # fallback lines. (This asserts the capture-never-empty invariant, not which
        # specific branch fires — that depends on whether claude is on the box.)
        import shutil
        import tempfile
        bash = shutil.which("bash") or "/bin/bash"
        adapter = os.path.join(self.ENGINE_DIR, "claude")
        payload = json.dumps({"system": "be terse", "prompt": "ping"})
        ccd = tempfile.mkdtemp(prefix="pds-ccd.")  # empty => unauthenticated
        try:
            env = dict(os.environ, CLAUDE_CONFIG_DIR=ccd)
            p = subprocess.run([bash, adapter], input=payload, capture_output=True,
                               text=True, env=env, timeout=60)
            out = (p.stdout + p.stderr).strip()
        finally:
            shutil.rmtree(ccd, ignore_errors=True)
        self.assertTrue(out, "engine adapter must never capture empty output")
        lower = out.lower()
        documented = ("claude not installed" in lower
                      or "not authenticated" in lower
                      or "re-run install.sh" in lower)
        self.assertTrue(documented,
                        "unauth/uninstalled must yield a documented fallback line, got: %r" % out)


class TestClaudePerRoomSessions(unittest.TestCase):
    """Per-room conversational memory: the claude adapter reads session_id+resume and
    keeps/resumes a Claude session so context persists within a room (thread) while
    rooms stay isolated. Offline: source-grep + flag-construction (no claude needed)."""

    ENGINE = os.path.join(REPO, "lib", "engine", "claude")
    RUNTIME = os.path.join(REPO, "libexec", "pds-bot-run")

    def test_adapter_reads_session_keys(self):
        with open(self.ENGINE) as f:
            src = f.read()
        self.assertIn('"session_id"', src, "adapter must read session_id")
        self.assertIn('"resume"', src, "adapter must read resume")
        self.assertIn("--resume", src, "adapter must resume an existing room session")
        self.assertIn("--session-id", src, "adapter must create a room session by id")

    def test_resume_skips_reapplying_persona(self):
        # On --resume the persona already lives in the session; --append-system-prompt
        # must only fire when CREATING (the no-session-id / new-session branches).
        with open(self.ENGINE) as f:
            lines = f.read().splitlines()
        resume_i = next(i for i, l in enumerate(lines) if "--resume" in l and "args+=" in l)
        # the resume branch line itself must not append the system prompt
        self.assertNotIn("append-system-prompt", lines[resume_i])

    def test_runtime_keys_session_per_thread(self):
        with open(self.RUNTIME) as f:
            src = f.read()
        self.assertIn(".sessions", src, "runtime must store per-thread session ids")
        self.assertIn("session_id=sid", src, "runtime must pass the room session to the engine")
        self.assertIn("uuid.uuid4()", src, "runtime must mint a session id for a new room")
        self.assertIn("resume", src, "runtime must resume an existing room session")

    def test_engine_reply_signature_accepts_session(self):
        # engine_reply must accept session_id+resume so the runtime can thread memory.
        import inspect
        from importlib.machinery import SourceFileLoader
        mod = SourceFileLoader("pds_bot_run", self.RUNTIME).load_module()
        sig = inspect.signature(mod.engine_reply)
        self.assertIn("session_id", sig.parameters)
        self.assertIn("resume", sig.parameters)


if __name__ == "__main__":
    unittest.main()
