#!/usr/bin/env python3
"""Unit tests for pds-forge's IRC line parsing: the PING/PONG reflex, the JOIN-on-001
gate, PRIVMSG sender+body extraction, and the `forge: <topic> $N` trigger.

These exercise the EXACT expressions pds-forge uses:
  - PONG:        t.startswith("PING")  ->  "PONG" + t[4:]
  - JOIN gate:   " 001 " in t and not joined
  - sender:      line.split("!", 1)[0].lstrip(":")
  - body:        line.split(" :", 1)[-1]
  - trigger:     TRIGGER_RE.match(msg) -> body -> BUDGET_RE -> topic
We don't open a socket; we feed canned RFC-1459 lines through the same string ops.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import pds_forge_copy as forge  # noqa: E402


def pong_for(line):
    """Mirror of Conn.feed: reply to a server PING. Returns the PONG line or None."""
    if line.startswith("PING"):
        return "PONG" + line[4:]
    return None


def is_welcome(line):
    """Mirror of the JOIN gate: numeric 001 = RPL_WELCOME."""
    return " 001 " in line


def privmsg_sender(line):
    """Mirror of Forge.loop: ':nick!user@host PRIVMSG #chan :text' -> 'nick'."""
    return line.split("!", 1)[0].lstrip(":")


def privmsg_body(line):
    """Mirror of Forge.loop: everything after the first ' :' is the message text."""
    return line.split(" :", 1)[-1]


class TestPingPong(unittest.TestCase):
    def test_pong_echoes_token(self):
        line = "PING :irc.local"
        self.assertEqual(pong_for(line), "PONG :irc.local")

    def test_pong_preserves_exact_suffix(self):
        line = "PING :LAG1234567890"
        self.assertEqual(pong_for(line), "PONG :LAG1234567890")

    def test_non_ping_returns_none(self):
        self.assertIsNone(pong_for(":nick!u@h PRIVMSG #forge :hello"))

    def test_ping_without_colon(self):
        # Some ircds send `PING token` with no leading colon; t[4:] keeps the space+token.
        self.assertEqual(pong_for("PING abc123"), "PONG abc123")


class TestWelcomeJoinGate(unittest.TestCase):
    def test_001_triggers_join(self):
        self.assertTrue(is_welcome(":irc.local 001 router :Welcome to the network"))

    def test_other_numerics_do_not(self):
        self.assertFalse(is_welcome(":irc.local 002 router :Your host is ..."))
        self.assertFalse(is_welcome(":irc.local 433 * router :Nickname is already in use"))

    def test_433_is_detectable_separately(self):
        # pds-forge checks " 433 " to notice a nick collision (currently a no-op pass).
        self.assertIn(" 433 ", ":irc.local 433 * router :Nickname is already in use")


class TestPrivmsgExtraction(unittest.TestCase):
    def test_sender_from_full_prefix(self):
        line = ":steve!steve@10.0.0.5 PRIVMSG #forge :forge: talk about backups $2"
        self.assertEqual(privmsg_sender(line), "steve")

    def test_body_after_first_colon_space(self):
        line = ":steve!steve@10.0.0.5 PRIVMSG #forge :forge: talk about backups $2"
        self.assertEqual(privmsg_body(line), "forge: talk about backups $2")

    def test_body_containing_colons_is_preserved(self):
        # split(" :", 1) only splits on the FIRST ' :' so colons in the text survive.
        line = ":steve!u@h PRIVMSG #forge :forge: ratio is 3:1 right? $1"
        self.assertEqual(privmsg_body(line), "forge: ratio is 3:1 right? $1")

    def test_bot_senders_are_ignored_by_loop(self):
        # Forge.loop skips messages from its own nicks (router + cyclopes) to avoid loops.
        nicks = set(forge.CYCLOPES) | {"router"}
        for nick in ("router", "arges", "brontes", "steropes"):
            line = ":%s!u@h PRIVMSG #forge :forge: spurious $1" % nick
            self.assertIn(privmsg_sender(line), nicks)
        self.assertNotIn(privmsg_sender(":steve!u@h PRIVMSG #forge :hi"), nicks)


class TestTriggerRegex(unittest.TestCase):
    """TRIGGER_RE = r'^\\s*forge\\b[:,]?\\s*(.+)$' (re.I) — opens a round."""

    def _trigger_to_topic_laps(self, msg):
        m = forge.TRIGGER_RE.match(msg)
        if not m:
            return None
        body = m.group(1)
        bm = forge.BUDGET_RE.search(body)
        laps = int(bm.group(1)) if bm else 1
        topic = forge.BUDGET_RE.sub("", body).strip()
        return topic, laps

    def test_basic_trigger_with_colon(self):
        self.assertEqual(self._trigger_to_topic_laps("forge: discuss zfs scrub cadence"),
                         ("discuss zfs scrub cadence", 1))

    def test_trigger_with_budget(self):
        self.assertEqual(self._trigger_to_topic_laps("forge: pick a backup target $3"),
                         ("pick a backup target", 3))

    def test_trigger_with_comma(self):
        self.assertEqual(self._trigger_to_topic_laps("forge, quick sanity check $2"),
                         ("quick sanity check", 2))

    def test_trigger_is_case_insensitive(self):
        out = self._trigger_to_topic_laps("FORGE: weigh in $1")
        self.assertEqual(out, ("weigh in", 1))

    def test_trigger_with_leading_whitespace(self):
        out = self._trigger_to_topic_laps("   forge: indented $1")
        self.assertEqual(out, ("indented", 1))

    def test_non_trigger_returns_none(self):
        # 'forget' starts with 'forge' chars but \b word-boundary blocks it.
        self.assertIsNone(self._trigger_to_topic_laps("forget the backups"))
        self.assertIsNone(self._trigger_to_topic_laps("the forge is hot"))
        self.assertIsNone(self._trigger_to_topic_laps("just chatting"))

    def test_bare_forge_word_is_not_a_trigger(self):
        # '(.+)' requires at least one char after 'forge' + optional sep/space.
        self.assertIsNone(self._trigger_to_topic_laps("forge"))

    def test_forge_colon_with_no_topic_yields_a_junk_topic(self):
        # CHARACTERIZATION of the REAL regex (documents a latent edge): because the
        # separator class is `[:,]?` (optional) and the topic is `(.+)`, the ':' in a
        # bare "forge:" is *captured as the topic*, not consumed as the separator —
        # so it opens a 1-lap round on the junk topic ":". A would-be hardening fix
        # is to make the separator non-optional or strip leading punctuation.
        self.assertEqual(self._trigger_to_topic_laps("forge:"), (":", 1))


if __name__ == "__main__":
    unittest.main()
