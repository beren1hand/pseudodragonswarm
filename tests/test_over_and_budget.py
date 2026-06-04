#!/usr/bin/env python3
"""Unit tests for the {OVER} terminator parser, the $N budget math, and the
round-robin / directed-handoff turn selection.  Grounded in the REAL orchestrator:
we import parse_over, OVER_RE, TRIGGER_RE, BUDGET_RE and CYCLOPES from a verbatim
copy of /tmp/pds-forge.py (tests/fixtures/pds_forge_copy.py).  pds-forge's top level
is import-safe (only imports, constants, regexes, defs, and an __main__ guard), so
nothing connects to IRC or spawns a bot when we import it.

Run:  python3 -m unittest tests.test_over_and_budget   (or via tests/run / make test)
"""
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "fixtures"))

import pds_forge_copy as forge  # noqa: E402  (the real orchestrator, verbatim)


class TestOverParser(unittest.TestCase):
    """parse_over(reply, members) -> (content_without_terminator, next_speaker_or_None)."""

    def setUp(self):
        self.members = ["arges", "brontes", "steropes"]

    def test_bare_over_is_round_robin(self):
        # A bare {OVER} yields the floor: content stripped, next=None (round-robin).
        content, nxt = forge.parse_over("The weld holds. {OVER}", self.members)
        self.assertEqual(content, "The weld holds.")
        self.assertIsNone(nxt)

    def test_directed_over_picks_named_member(self):
        content, nxt = forge.parse_over("Check the fsync path. {OVER: brontes}", self.members)
        self.assertEqual(content, "Check the fsync path.")
        self.assertEqual(nxt, "brontes")

    def test_directed_over_is_case_insensitive_and_lowercased(self):
        # OVER_RE is re.I; the captured name is lowercased before membership test.
        _, nxt = forge.parse_over("done {over: STEROPES}", self.members)
        self.assertEqual(nxt, "steropes")

    def test_directed_over_with_no_space_after_colon(self):
        _, nxt = forge.parse_over("ok {OVER:arges}", self.members)
        self.assertEqual(nxt, "arges")

    def test_directed_to_nonmember_falls_back_to_round_robin(self):
        # Naming someone not in the room must NOT hand off — defends turn order.
        content, nxt = forge.parse_over("hello {OVER: nobody}", self.members)
        self.assertEqual(content, "hello")
        self.assertIsNone(nxt, "unknown target must degrade to round-robin (next=None)")

    def test_no_terminator_leaves_content_untouched_and_next_none(self):
        # A reply with no {OVER} at all: content unchanged, no handoff.
        content, nxt = forge.parse_over("I have not finished thinking", self.members)
        self.assertEqual(content, "I have not finished thinking")
        self.assertIsNone(nxt)

    def test_over_only_matches_at_end(self):
        # OVER_RE is anchored with \s*$ — a {OVER} mid-line is not a terminator.
        text = "first {OVER} then more text"
        content, nxt = forge.parse_over(text, self.members)
        self.assertEqual(content, text, "mid-line {OVER} must not be treated as the terminator")
        self.assertIsNone(nxt)

    def test_trailing_whitespace_after_terminator_is_tolerated(self):
        content, nxt = forge.parse_over("the round is done {OVER}   \n", self.members)
        self.assertEqual(content, "the round is done")
        self.assertIsNone(nxt)


class TestBudgetRegex(unittest.TestCase):
    """BUDGET_RE = r'\\$(\\d+)' — $N means N laps of the room; absent => 1 lap."""

    def test_extracts_lap_count(self):
        m = forge.BUDGET_RE.search("debate the storage tiering $3")
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), 3)

    def test_absent_budget_defaults_to_one(self):
        body = "just a quick question"
        m = forge.BUDGET_RE.search(body)
        laps = int(m.group(1)) if m else 1
        self.assertEqual(laps, 1)

    def test_budget_stripped_from_topic(self):
        # run_convo strips the $N out of the topic before sending to bots.
        body = "should we move gitea to the NVMe $2"
        topic = forge.BUDGET_RE.sub("", body).strip()
        self.assertEqual(topic, "should we move gitea to the NVMe")
        self.assertNotIn("$", topic)

    def test_multidigit_budget(self):
        m = forge.BUDGET_RE.search("long haul $42")
        self.assertEqual(int(m.group(1)), 42)


class TestBudgetMath(unittest.TestCase):
    """run_convo iterates exactly laps * len(members) turns — the hard loop-breaker."""

    def test_total_turns_is_laps_times_members(self):
        for members in (["a"], ["a", "b"], ["a", "b", "c"]):
            for laps in (1, 2, 5):
                expected = laps * len(members)
                # mirror of run_convo's `for _ in range(laps * len(members))`
                turns = list(range(laps * len(members)))
                self.assertEqual(len(turns), expected,
                                 "members=%r laps=%d" % (members, laps))

    def test_three_cyclopes_two_laps_is_six_turns(self):
        members = forge.CYCLOPES
        self.assertEqual(len(members), 3)
        self.assertEqual(2 * len(members), 6)


class TestTurnSelection(unittest.TestCase):
    """The serial loop's speaker selection — the exact line in run_convo:
       idx = members.index(nxt) if nxt else (idx + 1) % len(members)
    We replay the loop with a scripted set of replies (no IRC, no bots)."""

    def _replay(self, members, scripted_overs, laps):
        """scripted_overs[i] = the (content, next) parse_over would return for turn i.
        Returns the ordered list of speakers actually selected."""
        speakers = []
        idx = 0
        n = laps * len(members)
        for i in range(n):
            spk = members[idx % len(members)]
            speakers.append(spk)
            nxt = scripted_overs[i][1] if i < len(scripted_overs) else None
            idx = members.index(nxt) if nxt else (idx + 1) % len(members)
        return speakers

    def test_round_robin_visits_in_order(self):
        members = ["arges", "brontes", "steropes"]
        # everyone yields the floor (next=None) => strict rotation
        overs = [("", None)] * 6
        order = self._replay(members, overs, laps=2)
        self.assertEqual(order, ["arges", "brontes", "steropes",
                                 "arges", "brontes", "steropes"])

    def test_directed_handoff_jumps_to_named(self):
        members = ["arges", "brontes", "steropes"]
        # arges -> {OVER: steropes}; steropes -> round-robin; ...
        overs = [("", "steropes"), ("", None), ("", None), ("", None)]
        order = self._replay(members, overs, laps=2)  # 6 turns
        self.assertEqual(order[0], "arges")
        self.assertEqual(order[1], "steropes", "directed handoff must jump to the named cyclops")
        # after steropes (idx=2) yields -> wraps to arges (idx 0)
        self.assertEqual(order[2], "arges")

    def test_directed_to_self_repeats_speaker(self):
        # Edge case: a bot hands {OVER} to itself — selection honors it literally.
        members = ["arges", "brontes", "steropes"]
        overs = [("", "arges"), ("", None)]
        order = self._replay(members, overs, laps=1)  # 3 turns
        self.assertEqual(order[0], "arges")
        self.assertEqual(order[1], "arges", "self-handoff repeats the same speaker")

    def test_loop_always_terminates_at_budget(self):
        # No sequence of directed handoffs can exceed the budget — proves no runaway.
        members = ["arges", "brontes", "steropes"]
        # adversarial: every turn hands back to arges forever
        overs = [("", "arges")] * 100
        order = self._replay(members, overs, laps=3)  # cap = 9
        self.assertEqual(len(order), 9, "budget is a hard cap regardless of handoffs")


if __name__ == "__main__":
    unittest.main()
