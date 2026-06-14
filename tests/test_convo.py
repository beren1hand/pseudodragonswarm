"""Unit tests for the shared conversation engine lib/pds_convo.py — the actual
run_round loop (the forge tests mirror the loop; these drive the real thing with
a scripted dispatch, no bots). stdlib unittest only.
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
import pds_convo as convo  # noqa: E402


class ParseOver(unittest.TestCase):
    def test_bare_is_round_robin(self):
        self.assertEqual(convo.parse_over("done {OVER}", ["a", "b"]), ("done", None))

    def test_directed_to_member(self):
        self.assertEqual(convo.parse_over("x {OVER: b}", ["a", "b"]), ("x", "b"))

    def test_directed_to_nonmember_degrades(self):
        self.assertEqual(convo.parse_over("x {OVER: z}", ["a", "b"]), ("x", None))

    def test_midline_over_not_terminator(self):
        self.assertEqual(convo.parse_over("a {OVER} b", ["a"]), ("a {OVER} b", None))


class ParseBudget(unittest.TestCase):
    def test_extracts_and_strips(self):
        self.assertEqual(convo.parse_budget("move gitea $3"), (3, "move gitea"))

    def test_absent_defaults(self):
        self.assertEqual(convo.parse_budget("just asking"), (1, "just asking"))

    def test_custom_default(self):
        self.assertEqual(convo.parse_budget("hi", default=5), (5, "hi"))


class RunRound(unittest.TestCase):
    def _run(self, members, replies, laps, **kw):
        seen, posts = [], []
        it = iter(replies)

        def dispatch(spk, prompt):
            seen.append(spk)
            return next(it)

        def post(nick, text):
            posts.append((nick, text))

        kw.setdefault("pause", 0)
        kw.setdefault("shuffle", False)
        kw.setdefault("announce", False)
        transcript = convo.run_round("topic", laps, members, dispatch, post, **kw)
        return seen, posts, transcript

    def test_round_robin_order(self):
        seen, _, _ = self._run(["a", "b", "c"], ["ok {OVER}"] * 6, laps=2)
        self.assertEqual(seen, ["a", "b", "c", "a", "b", "c"])

    def test_directed_handoff_jumps(self):
        # 2 laps * 3 members = 6 turns, so 6 scripted replies
        seen, _, _ = self._run(["a", "b", "c"],
                               ["x {OVER: c}", "y {OVER}", "z {OVER}",
                                "w {OVER}", "p {OVER}", "q {OVER}"], laps=2)
        self.assertEqual(seen[0], "a")
        self.assertEqual(seen[1], "c")  # jumped to directed target
        self.assertEqual(seen[2], "a")  # c yielded -> wraps to a

    def test_budget_is_hard_cap_against_adversarial_handoff(self):
        # every turn hands back to 'a' forever — must still stop at laps*members
        seen, _, _ = self._run(["a", "b", "c"], ["loop {OVER: a}"] * 100, laps=3)
        self.assertEqual(len(seen), 9)
        self.assertTrue(all(s == "a" for s in seen))

    def test_retry_on_silence(self):
        # first reply "(silence)" -> one retry; the turn still counts once
        seen, posts, _ = self._run(["a"], ["(silence)", "real answer {OVER}"], laps=1)
        self.assertEqual(seen, ["a", "a"])      # dispatched twice (retry)
        bot_posts = [t for n, t in posts if n == "a"]
        self.assertEqual(len(bot_posts), 1)     # but only one utterance posted
        self.assertIn("real answer", bot_posts[0])

    def test_transcript_strips_terminator(self):
        _, _, transcript = self._run(["a", "b"], ["hello {OVER}", "world {OVER}"], laps=1)
        self.assertEqual(transcript[0], "(topic) topic")
        body = "\n".join(transcript[1:])
        self.assertIn("a: hello", body)
        self.assertIn("b: world", body)
        self.assertNotIn("{OVER}", body)

    def test_custom_prompt_fn_used(self):
        captured = []

        def dispatch(spk, prompt):
            captured.append(prompt)
            return "ok {OVER}"

        convo.run_round("t", 1, ["a"], dispatch, lambda n, x: None,
                        prompt_fn=lambda spk, m, tr: "PROMPT-FOR-" + spk,
                        pause=0, shuffle=False, announce=False)
        self.assertEqual(captured, ["PROMPT-FOR-a"])


if __name__ == "__main__":
    unittest.main()
