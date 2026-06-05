#!/usr/bin/env python3
"""Regression tests for pds-forge's Conn output buffering.

THE BUG these lock down: ngircd's default MaxNickLength is 9 (RFC 2812). A bot named
"hephaestus" (10 chars) is rejected (432), never finishes registration, and the half-open
connection is reaped on a ~22s timer — over and over. Each reap resets the connection, and
the OLD code sent PRIVMSG the instant a turn was ready, even if we'd just been kicked and
hadn't re-JOINed yet — ngircd silently drops a PRIVMSG to a channel you're not in, so the
bot's turn vanished from #forge while the orchestrator logged it as delivered.

THE FIX, asserted here: Conn.say() QUEUES; nothing is written to the channel until JOIN is
confirmed by RPL_ENDOFNAMES (366). A reconnect re-buffers until the new JOIN confirms, so no
turn is lost. (The server-side half — MaxNickLength = 32 — lives in share/forge/ngircd.conf.)

No real socket: a FakeSock feeds canned RFC-1459 lines through the exact same Conn code path.
"""
import os
import sys
import io
import contextlib
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import pds_forge_copy as forge  # noqa: E402


class FakeSock:
    """A non-blocking socket stand-in: sendall accumulates, recv hands back queued
    server lines (BlockingIOError when empty, like a real non-blocking socket)."""
    def __init__(self):
        self.sent = b""
        self.inbox = []

    def setblocking(self, *_):
        pass

    def sendall(self, b):
        self.sent += b

    def recv(self, _n):
        if self.inbox:
            return self.inbox.pop(0)
        raise BlockingIOError()

    def close(self):
        pass

    def feed_server(self, text):
        self.inbox.append(text.encode())


class TestConnBuffersUntilJoined(unittest.TestCase):
    def setUp(self):
        # No real sleeps (Conn._flush / _reconnect sleep), no real sockets.
        self._sleep = forge.time.sleep
        forge.time.sleep = lambda *_a, **_k: None
        self.fake = FakeSock()
        self._mkconn = forge.socket.create_connection
        forge.socket.create_connection = lambda *_a, **_k: self.fake
        self.c = forge.Conn("hephaestus")  # the 10-char nick that exposed the bug

    def tearDown(self):
        forge.time.sleep = self._sleep
        forge.socket.create_connection = self._mkconn

    def _welcome(self):
        self.fake.feed_server(":forge 001 hephaestus :Welcome\r\n")
        self.c.feed()

    def _names_done(self):
        self.fake.feed_server(":forge 366 hephaestus #forge :End of /NAMES list\r\n")
        self.c.feed()

    def test_registration_sends_nick_and_user(self):
        self.assertIn(b"NICK hephaestus", self.fake.sent)
        self.assertIn(b"USER hephaestus", self.fake.sent)

    def test_say_before_join_is_buffered_not_sent(self):
        self.c.say("the weld holds {OVER}")
        self.assertNotIn(b"PRIVMSG", self.fake.sent)
        self.assertTrue(self.c.pending)

    def test_001_triggers_join_but_not_joined_until_366(self):
        self._welcome()
        self.assertIn(b"JOIN #forge", self.fake.sent)
        self.assertFalse(self.c.joined)  # JOIN sent, but not confirmed yet

    def test_366_confirms_join_and_flushes_buffer(self):
        self.c.say("queued line {OVER}")
        self._welcome()
        self.assertNotIn(b"PRIVMSG", self.fake.sent)  # still buffered after 001
        self._names_done()
        self.assertTrue(self.c.joined)
        self.assertIn(b"PRIVMSG #forge :queued line {OVER}", self.fake.sent)
        self.assertEqual(self.c.pending, [])

    def test_say_after_joined_sends_immediately(self):
        self._welcome()
        self._names_done()
        self.c.say("immediate {OVER}")
        self.assertIn(b"PRIVMSG #forge :immediate {OVER}", self.fake.sent)

    def test_reconnect_rebuffers_until_rejoined(self):
        # Get fully joined, then simulate the server reaping us (recv -> b"").
        self._welcome()
        self._names_done()
        self.fake.inbox.append(b"")  # EOF -> Conn._reconnect()
        self.c.feed()
        self.assertFalse(self.c.joined)        # reconnect reset the join state
        self.c.say("post-reap turn {OVER}")    # must NOT go out into the void
        self.assertNotIn(b"post-reap turn", self.fake.sent.split(b"JOIN")[0])
        self.assertTrue(self.c.pending)
        # New registration completes -> the held turn lands, exactly once.
        self._welcome()
        self._names_done()
        self.assertEqual(self.fake.sent.count(b"PRIVMSG #forge :post-reap turn {OVER}"), 1)

    def test_432_nick_error_is_logged_not_silent(self):
        self.fake.feed_server(":forge 432 * hephaestus :Erroneous nickname\r\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.c.feed()
        self.assertIn("nick error for hephaestus", buf.getvalue())

    def test_ping_gets_pong(self):
        self.fake.feed_server("PING :forge.local\r\n")
        self.c.feed()
        self.assertIn(b"PONG :forge.local", self.fake.sent)


if __name__ == "__main__":
    unittest.main()
