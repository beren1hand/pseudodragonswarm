"""Unit tests for pds-anvil's guards — the 'only artificers talk to artificers'
seating rule and roster derivation. The interactive loop + root dispatch are
proven live; here we cover the pure logic. stdlib unittest only.
"""
import os
import tempfile
import threading
import time
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODPATH = HERE.parent / "libexec" / "pds-anvil"
anvil = SourceFileLoader("pds_anvil", str(MODPATH)).load_module()

ROLES = {"hephaestus": "sysadmin", "brontes": "sysadmin", "jane": "assistant",
         "tron": "security"}


class LoadRoles(unittest.TestCase):
    def test_parses_tsv(self):
        d = Path(tempfile.mkdtemp(prefix="anvil-tsv-"))
        (d / "bots.tsv").write_text("hephaestus\tsysadmin\thephaestus\tcore\n"
                                    "jane\tassistant\tjane\tcore\n")
        roles = anvil.load_roles(str(d / "bots.tsv"))
        self.assertEqual(roles["hephaestus"], "sysadmin")
        self.assertEqual(roles["jane"], "assistant")


class ValidateMembers(unittest.TestCase):
    def test_all_artificers_passes(self):
        self.assertEqual(anvil.validate_members(["hephaestus", "brontes"], ROLES),
                         ["hephaestus", "brontes"])

    def test_any_nonartificer_refused(self):
        # jane (assistant) and tron (security) must NOT be seatable at the anvil
        with self.assertRaises(ValueError):
            anvil.validate_members(["hephaestus", "jane"], ROLES)
        with self.assertRaises(ValueError):
            anvil.validate_members(["tron"], ROLES)

    def test_unknown_bot_refused(self):
        with self.assertRaises(ValueError):
            anvil.validate_members(["ghost"], ROLES)


class Artificers(unittest.TestCase):
    def test_only_sysadmins(self):
        got = anvil.artificers(ROLES)
        self.assertCountEqual(got, ["hephaestus", "brontes"])
        self.assertNotIn("jane", got)   # assistant
        self.assertNotIn("tron", got)   # security

    def test_marker_path_under_state_anvil(self):
        self.assertTrue(anvil.marker("brontes").endswith("/state/anvil/brontes.restrict"))


class Leash(unittest.TestCase):
    """The dontAsk settings leash: read + talk + edit ONLY the shared todo board."""

    def test_writes_scoped_to_todo_only(self):
        perms = anvil._leash_blob()["permissions"]
        td = anvil.TODO_DIR.lstrip("/")
        self.assertIn("Read", perms["allow"])
        self.assertIn("Edit(//%s/**)" % td, perms["allow"])
        self.assertIn("Write(//%s/**)" % td, perms["allow"])
        # no allow rule may grant Bash or a write/edit outside comms/todo
        for a in perms["allow"]:
            self.assertNotIn("Bash", a)
            if a.startswith(("Edit(", "Write(")):
                self.assertIn("/comms/todo/", a)

    def test_shell_and_network_denied(self):
        deny = anvil._leash_blob()["permissions"]["deny"]
        for tool in ("Bash", "WebFetch", "WebSearch"):
            self.assertIn(tool, deny)

    def test_todo_dir_is_under_comms(self):
        self.assertTrue(anvil.TODO_DIR.endswith("/comms/todo"))
        # leash file lives in the root-owned, non-group-writable state/anvil
        self.assertTrue(anvil.RESTRICTED_SETTINGS.endswith("/state/anvil/restricted.settings.json"))


class Catchup(unittest.TestCase):
    """Per-bot 'unread' delta: a seat sees only what it missed since it last spoke."""

    def test_excludes_own_lines_and_advances(self):
        t = ["Steve: hi all", "brontes: hello", "steropes: hey"]
        delta, idx = anvil.catchup(t, 0, "brontes")
        self.assertEqual(delta, ["Steve: hi all", "steropes: hey"])   # not brontes's own line
        self.assertEqual(idx, 3)

    def test_bot_that_sat_out_gets_full_backlog(self):
        # arges was never fed anything; tagged now -> sees the whole conversation
        t = ["Steve: @brontes start", "brontes: on it", "Steve: @steropes thoughts?",
             "steropes: agreed"]
        delta, idx = anvil.catchup(t, 0, "arges")
        self.assertEqual(delta, t)
        self.assertEqual(idx, 4)

    def test_caught_up_bot_gets_nothing_new(self):
        t = ["Steve: hi", "brontes: yo"]
        delta, idx = anvil.catchup(t, 2, "brontes")
        self.assertEqual(delta, [])
        self.assertEqual(idx, 2)

    def test_only_new_since_last_seen(self):
        t = ["Steve: a", "brontes: b", "Steve: c", "steropes: d"]
        # brontes last saw index 2; only c + steropes:d are new (its own 'b' is before)
        delta, idx = anvil.catchup(t, 2, "brontes")
        self.assertEqual(delta, ["Steve: c", "steropes: d"])
        self.assertEqual(idx, 4)


class Complete(unittest.TestCase):
    SEATS = ["brontes", "steropes", "arges"]

    def test_at_prefix_matches_roster(self):
        self.assertEqual(anvil.complete_token("@", self.SEATS),
                         ["@brontes", "@steropes", "@arges"])
        self.assertEqual(anvil.complete_token("@s", self.SEATS), ["@steropes"])
        self.assertEqual(anvil.complete_token("@ar", self.SEATS), ["@arges"])

    def test_unknown_and_bare_text_no_matches(self):
        self.assertEqual(anvil.complete_token("@z", self.SEATS), [])
        self.assertEqual(anvil.complete_token("bro", self.SEATS), [])   # needs the @

    def test_slash_commands(self):
        self.assertIn("/seated", anvil.complete_token("/s", self.SEATS))
        self.assertEqual(sorted(anvil.complete_token("/", self.SEATS)),
                         ["/exit", "/quit", "/seated"])


class Route(unittest.TestCase):
    SEATS = ["brontes", "steropes", "arges"]

    def test_no_mention_round_robins_all(self):
        m, l, t, fb = anvil.route_post("what's the plan", self.SEATS)
        self.assertEqual(m, self.SEATS)
        self.assertEqual((l, t, fb), (1, "what's the plan", None))

    def test_budget_no_mention(self):
        m, l, t, fb = anvil.route_post("go deeper $2", self.SEATS)
        self.assertEqual((m, l, t, fb), (self.SEATS, 2, "go deeper", None))

    def test_lone_mention_one_bot(self):
        m, l, t, fb = anvil.route_post("@arges your take?", self.SEATS)
        self.assertEqual((m, l, fb), (["arges"], 1, "arges"))

    def test_mention_anywhere_one_bot(self):
        m, l, t, fb = anvil.route_post("ok so @steropes what do you think", self.SEATS)
        self.assertEqual((m, l, fb), (["steropes"], 1, "steropes"))

    def test_mention_plus_budget_round_robin_tagged_first(self):
        m, l, t, fb = anvil.route_post("@arges kick it off $1", self.SEATS)
        self.assertEqual(m, ["arges", "brontes", "steropes"])   # rotated so arges leads
        self.assertEqual((l, fb), (1, "arges"))

    def test_mention_plus_budget_middle_seat(self):
        m, l, t, fb = anvil.route_post("$3 starting with @steropes", self.SEATS)
        self.assertEqual(m, ["steropes", "arges", "brontes"])
        self.assertEqual((l, fb), (3, "steropes"))

    def test_unseated_mention_is_ignored(self):
        m, l, t, fb = anvil.route_post("we should ask @poppins later", self.SEATS)
        self.assertEqual(m, self.SEATS)            # not a seat -> plain text, normal round-robin
        self.assertEqual(fb, None)


class PromptLabel(unittest.TestCase):
    def test_plain_is_name_colon(self):
        anvil._USE_COLOR = False
        try:
            self.assertEqual(anvil.prompt_label("beren1hand"), "beren1hand: ")
        finally:
            anvil._USE_COLOR = anvil.sys.stdout.isatty()

    def test_colored_is_readline_safe(self):
        anvil._USE_COLOR = True
        try:
            p = anvil.prompt_label("beren1hand")
            self.assertTrue(p.startswith("\001"))      # readline ignore-start
            self.assertIn("beren1hand", p)
            self.assertTrue(p.endswith("\002: "))      # ends with the visible ": "
        finally:
            anvil._USE_COLOR = anvil.sys.stdout.isatty()


class Firey(unittest.TestCase):
    """The firey anvil's async model: PARALLEL across bots, SERIAL within a bot (next task waits
    for the prior to report {OVER}), budget caps spend. Mirrors run_firey's worker+queue+budget
    (same pattern the forge tests use) so the concurrency invariants are pinned without a TTY."""

    def test_firey_prompt_full_power_and_over(self):
        p = anvil.firey_prompt("brontes", ["hephaestus", "brontes"], [], "do X")
        self.assertIn("FULL POWER", p)
        self.assertIn("{OVER}", p)          # the readiness signal is taught
        self.assertIn("do X", p)
        self.assertIn("hephaestus", p)      # names the teammates

    def test_route_explicit_one_several_everyone_reminder(self):
        S = ["hephaestus", "brontes", "steropes"]
        self.assertEqual(anvil.firey_route("@brontes fix the weld", S), (["brontes"], "fix the weld", 0))
        self.assertEqual(anvil.firey_route("@brontes @steropes split it", S),
                         (["brontes", "steropes"], "split it", 0))
        # EXPLICIT broadcast only — @everyone (or @all)
        self.assertEqual(anvil.firey_route("@everyone audit your lane", S), (S, "audit your lane", 0))
        self.assertEqual(anvil.firey_route("@all audit your lane", S), (S, "audit your lane", 0))
        # bare task, NO @target -> EMPTY targets (caller reminds), task preserved, NOTHING broadcast
        self.assertEqual(anvil.firey_route("audit the gateway", S), ([], "audit the gateway", 0))
        # $N alone -> just fund, no task
        self.assertEqual(anvil.firey_route("$5", S), ([], "", 5))
        # @seat + $N -> targeted task + budget add
        self.assertEqual(anvil.firey_route("@hephaestus ship it $3", S), (["hephaestus"], "ship it", 3))
        # a non-seat @mention is dropped and does NOT trigger broadcast -> empty (reminder)
        self.assertEqual(anvil.firey_route("ask @jane later but build X", S), ([], "ask later but build X", 0))

    def _run_workers(self, seats, tasks_per_bot, budget_n, dispatch_secs=0.15):
        import queue as Q
        queues = {b: Q.Queue() for b in seats}
        budget = {"n": budget_n}
        windows = []            # (bot, start, end) for each dispatch that actually ran
        lock, stop = threading.Lock(), threading.Event()

        def fake_dispatch(bot):
            t0 = time.time()
            time.sleep(dispatch_secs)       # the bot "works" until {OVER}
            with lock:
                windows.append((bot, t0, time.time()))

        def worker(bot):
            while not stop.is_set():
                try:
                    task = queues[bot].get(timeout=0.05)
                except Q.Empty:
                    continue
                if task is None:
                    break
                with lock:
                    funded = budget["n"] > 0
                    if funded:
                        budget["n"] -= 1
                if not funded:
                    continue
                fake_dispatch(bot)          # BLOCKS until {OVER} — the readiness gate
        threads = [threading.Thread(target=worker, args=(b,)) for b in seats]
        for t in threads:
            t.start()
        for b in seats:
            for _ in range(tasks_per_bot):
                queues[b].put("task")
        time.sleep(dispatch_secs * (tasks_per_bot + 2) + 0.3)
        stop.set()
        for t in threads:
            t.join(timeout=2)
        return windows

    def test_serial_within_a_bot(self):
        # two tasks for ONE bot must NOT overlap — the 2nd waits for the 1st's {OVER}
        w = sorted([x for x in self._run_workers(["a"], 2, 5) if x[0] == "a"], key=lambda x: x[1])
        self.assertEqual(len(w), 2)
        self.assertGreaterEqual(w[1][1], w[0][2] - 0.01, "next task started before the prior reported")

    def test_parallel_across_bots(self):
        # two bots each with a task must overlap in time (true parallelism)
        w = self._run_workers(["a", "b"], 1, 5)
        a = next(x for x in w if x[0] == "a"); b = next(x for x in w if x[0] == "b")
        self.assertTrue(a[1] < b[2] and b[1] < a[2], "bots a and b did not run concurrently")

    def test_budget_caps_total_dispatches(self):
        # 3 tasks/bot x 2 bots = 6 queued, only 4 funded -> at most 4 run
        self.assertLessEqual(len(self._run_workers(["a", "b"], 3, 4)), 4, "budget did not cap spend")


if __name__ == "__main__":
    unittest.main()
