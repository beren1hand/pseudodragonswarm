#!/usr/bin/env python3
"""Unit tests for pds-telegram's spool routing + dead-letter mechanics — the comms spine.
Hermetic: no network, no 1Password, no live bots. Covers the exact machinery around the
silent-send-failure bug (a failed send must be dead-lettered, never dropped), the spool-name
parse (incl. hyphenated bot names), and strip_md's plain-text backstop.

Run: python3 tests/test_telegram_spool.py
"""
import os
import shutil
import tempfile
import unittest
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
tg = SourceFileLoader("pds_telegram", os.path.join(LIBEXEC, "pds-telegram")).load_module()


class SpoolNameTest(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(tg.parse_spool_name("tg-poppins-8661840087-1720000000.reply"),
                         ("poppins", "8661840087"))

    def test_hyphenated_bot_name(self):
        # rsplit-from-the-right: chat+ts are the last two fields, the bot keeps its hyphens
        self.assertEqual(tg.parse_spool_name("tg-langdon-symbologist-123-1720.reply"),
                         ("langdon-symbologist", "123"))

    def test_photo_extension(self):
        self.assertEqual(tg.parse_spool_name("tg-jane-456-1720.photo"), ("jane", "456"))

    def test_negative_group_chat_id(self):
        # GROUP chats are negative — the minus must survive and never bleed into the bot name
        self.assertEqual(tg.parse_spool_name("tg-langdon_symbologist--5417573548-1720.reply"),
                         ("langdon_symbologist", "-5417573548"))

    def test_negative_chat_with_hyphenated_bot(self):
        self.assertEqual(tg.parse_spool_name("tg-two-part--100123-1720.reply"),
                         ("two-part", "-100123"))

    def test_group_chat_id_is_a_known_limitation(self):
        # Group chat ids are NEGATIVE (e.g. -1001234). The hyphen-delimited spool name
        # `tg-<bot>-<chat>-<ts>` can't represent them unambiguously — the leading '-' reads as a
        # field separator, so rsplit mis-splits (bot gains a trailing '-', chat loses its sign).
        # This is WHY group replies use council's direct TG_TOKEN path, not the spool; today every
        # spooled chat is a private (positive) id. Pinned so a future group-via-spool feature MUST
        # fix the naming first (see comms/todo/open/telegram-spool-negative-chat.md).
        self.assertEqual(tg.parse_spool_name("tg-scotty--1001234-1720.reply"),
                         ("scotty-", "1001234"))

    def test_malformed_returns_none(self):
        self.assertIsNone(tg.parse_spool_name("tg-onlyonefield.reply"))
        self.assertIsNone(tg.parse_spool_name("garbage-no-prefix.reply"))
        self.assertIsNone(tg.parse_spool_name("tg--123-1720.reply"))   # empty bot


class DeadletterTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def _spool(self, name, body="hi"):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(body)
        return p

    def test_moves_to_failed_subdir(self):
        p = self._spool("tg-jane-42-1720.reply")
        tg.deadletter(p)
        self.assertFalse(os.path.exists(p), "original must be gone")
        moved = os.path.join(self.d, "failed", "tg-jane-42-1720.reply")
        self.assertTrue(os.path.exists(moved), "must land in failed/")
        self.assertEqual(open(moved).read(), "hi", "content preserved for recovery")

    def test_creates_failed_dir_idempotently(self):
        tg.deadletter(self._spool("tg-a-1-1.reply"))
        tg.deadletter(self._spool("tg-b-2-2.reply"))
        failed = os.path.join(self.d, "failed")
        self.assertEqual(sorted(os.listdir(failed)), ["tg-a-1-1.reply", "tg-b-2-2.reply"])

    def test_missing_file_is_swallowed(self):
        tg.deadletter(os.path.join(self.d, "does-not-exist.reply"))  # must not raise


class StripMdTest(unittest.TestCase):
    """strip_md is the plain-text backstop — Telegram sends without parse_mode, so raw markdown
    would otherwise show its markers. A bug here means every bot's messages look wrong."""
    def test_bold_italic_code(self):
        self.assertEqual(tg.strip_md("**bold** and *italic* and `code`"), "bold and italic and code")

    def test_headings_and_bullets(self):
        self.assertEqual(tg.strip_md("# Title"), "Title")
        self.assertEqual(tg.strip_md("- one\n- two"), "• one\n• two")

    def test_plain_text_untouched(self):
        plain = "just a normal sentence, 3*4=12 math aside"
        self.assertEqual(tg.strip_md(plain), plain)


class SpineTest(unittest.TestCase):
    """The postmaster-spine seams: policy routing + kernel-proven spool attribution."""

    def setUp(self):
        self.swarm = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.swarm, "state", "postman"))
        import pwd as _pwd
        self.me = _pwd.getpwuid(os.getuid()).pw_name
        with open(os.path.join(self.swarm, "state", "bots.tsv"), "w") as f:
            f.write("mybot\trole\t%s\tcore\tbrains/mybot\tuniversal\tlair\n" % self.me)
            f.write("ghostbot\trole\tno-such-user-xyz\tcore\t\tuniversal\tlair\n")

    def tearDown(self):
        shutil.rmtree(self.swarm, ignore_errors=True)

    def test_spine_deliver_routes_by_postman_policy(self):
        self.assertFalse(tg.spine_deliver(self.swarm, "mybot", "telegram/wwfbi"))
        with open(os.path.join(self.swarm, "state", "postman", "policy.tsv"), "w") as f:
            f.write("mybot\ttelegram\tdeliver\n")
        self.assertTrue(tg.spine_deliver(self.swarm, "mybot", "telegram/wwfbi"))
        self.assertFalse(tg.spine_deliver(self.swarm, "mybot", "bmail"))

    def test_spool_owner_ok_accepts_own_file(self):
        f = os.path.join(self.swarm, "tg-mybot-1-2.reply")
        open(f, "w").write("hi")
        self.assertTrue(tg.spool_owner_ok(f, "mybot", self.swarm))

    def test_spool_owner_ok_rejects_wrong_owner(self):
        # file owned by me, but the named bot maps to a nonexistent user -> reject
        f = os.path.join(self.swarm, "tg-ghostbot-1-2.reply")
        open(f, "w").write("hi")
        self.assertFalse(tg.spool_owner_ok(f, "ghostbot", self.swarm))

    def test_spool_owner_ok_accepts_root_owned(self):
        # root-owned files pass (the bridge/framework may stage system messages)
        self.assertTrue(tg.spool_owner_ok("/etc/hostname", "anybot", self.swarm))

    def test_local_stamp_has_date_and_time(self):
        s = tg.local_stamp()
        self.assertRegex(s, r"^\w{3} \d{4}-\d{2}-\d{2} \d{2}:\d{2}")


if __name__ == "__main__":
    unittest.main()
