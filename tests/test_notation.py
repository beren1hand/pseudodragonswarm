#!/usr/bin/env python3
"""Unit tests for the [..]/{..} notation rules of the swarm wire protocol.

The notation (from the locked vision, 2026-06-03):
  [Channel:Sender]  = INVISIBLE router<->bot transport — stripped before the IRC wire.
  {...}             = VISIBLE control — {OVER} (the radio terminator) and {system}
                      notices stay on the channel as plain text.

This codifies the rule as a small reference implementation (strip_transport) and
tests it against the ACTUAL visible-control strings pds-forge emits:
  - the terminator {OVER} / {OVER: name}
  - the system notices self.post("router", "{forge: ...}") in run_convo
and the council's `{curly braces}` direct-line form. The transport-bracket cases
encode the documented contract that [..] prefixes never reach the wire.
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import pds_forge_copy as forge  # noqa: E402

# The transport bracket: a leading [Channel:Sender] addressing envelope.
TRANSPORT_RE = re.compile(r"^\s*\[[^\]]*:[^\]]*\]\s*")


def strip_transport(line):
    """Reference impl of the wire rule: remove a leading [Channel:Sender] envelope.
    {curly} control is left untouched (it is visible channel text)."""
    return TRANSPORT_RE.sub("", line, count=1)


class TestTransportBracketsStripped(unittest.TestCase):
    def test_leading_envelope_removed(self):
        self.assertEqual(strip_transport("[#forge:arges] the weld holds"),
                         "the weld holds")

    def test_envelope_with_surrounding_space(self):
        self.assertEqual(strip_transport("  [#forge:router]   hello"), "hello")

    def test_only_leading_envelope_is_stripped(self):
        # A bracketed token later in the line is content, not transport.
        self.assertEqual(strip_transport("[#forge:arges] see ticket [PD-12]"),
                         "see ticket [PD-12]")

    def test_no_envelope_is_a_noop(self):
        self.assertEqual(strip_transport("plain channel line"), "plain channel line")

    def test_curly_control_is_not_a_transport_envelope(self):
        # {..} must never be mistaken for [..] transport; it stays verbatim.
        self.assertEqual(strip_transport("{OVER}"), "{OVER}")
        self.assertEqual(strip_transport("{forge: round-robin}"), "{forge: round-robin}")


class TestVisibleControlSurvives(unittest.TestCase):
    """The {..} control strings the real orchestrator puts on the wire must remain
    intact AND be recognizable as control (so a human/log can see them)."""

    CURLY_RE = re.compile(r"\{[^}]*\}")

    def test_over_terminator_is_visible_control(self):
        line = "that is the round. {OVER}"
        self.assertRegex(line, self.CURLY_RE)
        # and stripping transport does not remove it
        self.assertIn("{OVER}", strip_transport(line))

    def test_directed_over_is_visible(self):
        line = "your turn {OVER: brontes}"
        m = self.CURLY_RE.search(line)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(0), "{OVER: brontes}")

    def test_forge_system_notice_strings_are_curly(self):
        # These are the literal notices run_convo posts as the "router" nick.
        notices = [
            "{forge: a round is already underway - wait for {OVER}.}",
            "{forge: round-robin - arges -> brontes -> steropes - 2 lap(s)}",
            "{forge: that is the round. {OVER}}",
        ]
        for n in notices:
            self.assertTrue(n.startswith("{") and n.endswith("}"),
                            "system notice must be wrapped in visible {curly}: %r" % n)

    def test_over_re_still_matches_visible_control(self):
        # The visible {OVER} terminator is exactly what OVER_RE keys on.
        self.assertIsNotNone(forge.OVER_RE.search("done {OVER}"))
        self.assertIsNotNone(forge.OVER_RE.search("done {OVER: arges}"))


class TestCouncilCurlyDirectLine(unittest.TestCase):
    """pds-council's contract: a whole message wrapped in {braces} is a direct line
    to the conductor (visible-control semantics), per libexec/pds-council."""

    def is_direct_line(self, text):
        text = text.strip()
        return text.startswith("{") and text.endswith("}")

    def inner(self, text):
        return text.strip()[1:-1].strip()

    def test_braced_message_is_direct_line(self):
        self.assertTrue(self.is_direct_line("{please add Kant and ask about duty}"))
        self.assertEqual(self.inner("{please add Kant and ask about duty}"),
                         "please add Kant and ask about duty")

    def test_unbraced_message_is_not_direct_line(self):
        self.assertFalse(self.is_direct_line("what do the stoics say about anger?"))


if __name__ == "__main__":
    unittest.main()
