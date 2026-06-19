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

    def test_shell_denied_web_allowed(self):
        # policy (2026-06-18): "no shell stuff except the planning board, web is fine".
        perms = anvil._leash_blob()["permissions"]
        self.assertIn("Bash", perms["deny"])                 # no shell, period
        for tool in ("WebFetch", "WebSearch"):
            self.assertIn(tool, perms["allow"])              # research while leashed is fine
            self.assertNotIn(tool, perms["deny"])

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
    """firey's model: ONE shared thread, per-seat read-pointer + 'tagged' flag; a tagged+free seat
    is served the WHOLE unread thread (multiple tags BATCH into one delivery), parallel across seats.
    Mirrors run_firey's pending/catchup loop (the forge-test pattern) so it's pinned without a TTY."""

    def test_firey_prompt_full_power_and_thread(self):
        p = anvil.firey_prompt("brontes", ["hephaestus", "brontes"],
                               ["Steve -> @brontes: do X", "steropes: did Y"])
        self.assertIn("FULL POWER", p)
        self.assertIn("{OVER}", p)          # the readiness signal is taught
        self.assertIn("do X", p)            # the WHOLE unread thread is delivered
        self.assertIn("did Y", p)
        self.assertIn("hephaestus", p)      # names the teammates

    def test_route_explicit_one_several_everyone_reminder(self):
        S = ["hephaestus", "brontes", "steropes"]
        self.assertEqual(anvil.firey_route("@brontes fix the weld", S), (["brontes"], "fix the weld"))
        self.assertEqual(anvil.firey_route("@brontes @steropes split it", S),
                         (["brontes", "steropes"], "split it"))
        # EXPLICIT broadcast only — @everyone (or @all)
        self.assertEqual(anvil.firey_route("@everyone audit your lane", S), (S, "audit your lane"))
        self.assertEqual(anvil.firey_route("@all audit your lane", S), (S, "audit your lane"))
        # bare task, NO @target -> EMPTY targets (caller reminds), task preserved, NOTHING broadcast
        self.assertEqual(anvil.firey_route("audit the gateway", S), ([], "audit the gateway"))
        # no budget in firey: a stray '$N' is stripped from the task, not a fund
        self.assertEqual(anvil.firey_route("@hephaestus ship it $3", S), (["hephaestus"], "ship it"))
        self.assertEqual(anvil.firey_route("$5", S), ([], ""))     # just '$N' -> nothing
        # a non-seat @mention is dropped and does NOT trigger broadcast -> empty (reminder)
        self.assertEqual(anvil.firey_route("ask @jane later but build X", S), ([], "ask later but build X"))
        # a space after '@' is tolerated: IRC clients tab-complete the nick AFTER the '@' -> '@ bot'
        self.assertEqual(anvil.firey_route("@ steropes say hi", S), (["steropes"], "say hi"))
        self.assertEqual(anvil.firey_route("@ brontes @ steropes split it", S),
                         (["brontes", "steropes"], "split it"))
        self.assertEqual(anvil.firey_route("@ everyone audit your lane", S), (S, "audit your lane"))
        # but a bare name with NO '@' is still just prose -> tags nobody
        self.assertEqual(anvil.firey_route("steropes already handled that", S), ([], "steropes already handled that"))

    def test_route_lineup_named_bots_are_the_ordered_participants(self):
        S = ["arges", "brontes", "steropes", "hephaestus"]
        # named bots, IN THE ORDER WRITTEN, are the lineup (+ $N laps)
        self.assertEqual(anvil.route_lineup("@arges @hephaestus explain it $3", S),
                         (["arges", "hephaestus"], 3, "explain it"))
        # order is exactly as written, not seat order
        self.assertEqual(anvil.route_lineup("@steropes @brontes go $2", S),
                         (["steropes", "brontes"], 2, "go"))
        # no mention -> the full roster, default 1 lap
        self.assertEqual(anvil.route_lineup("open question", S), (S, 1, "open question"))
        # @everyone / @all -> full roster
        self.assertEqual(anvil.route_lineup("@everyone status $2", S), (S, 2, "status"))
        # de-dup repeats + drop non-seats, preserving order
        self.assertEqual(anvil.route_lineup("@arges @arges @jane @brontes x", S),
                         (["arges", "brontes"], 1, "x"))
        # space-tolerant '@ name' (a tab-completed nick)
        self.assertEqual(anvil.route_lineup("@ arges @ hephaestus weigh in $3", S),
                         (["arges", "hephaestus"], 3, "weigh in"))

    def _serves(self, seats, preload, dispatch_secs=0.12):
        """Mirror run_firey's pending/catchup worker. `preload` = {bot: [task strings]} tagged into
        the shared thread before the workers run. Returns serves: [(bot, delivered_lines, start, end)]."""
        transcript, seen = [], {b: 0 for b in seats}
        pending = {b: False for b in seats}
        serves = []
        lock, stop = threading.Lock(), threading.Event()
        for b, tasks in preload.items():            # tag(s) land in the one shared thread
            for tk in tasks:
                transcript.append("Steve -> @%s: %s" % (b, tk))
            pending[b] = True

        def catchup(bot):                            # the per-seat unread delta (own lines excluded)
            d = [ln for ln in transcript[seen[bot]:] if not ln.startswith(bot + ":")]
            seen[bot] = len(transcript)
            return d

        def worker(bot):
            while not stop.is_set():
                with lock:
                    go = pending[bot]
                    if go:
                        pending[bot] = False
                        delta = catchup(bot)
                if not go:
                    time.sleep(0.02); continue
                if not delta:
                    continue
                t0 = time.time()
                time.sleep(dispatch_secs)            # the bot "works" the whole batch until {OVER}
                with lock:
                    transcript.append("%s: done" % bot)
                    serves.append((bot, delta, t0, time.time()))
        threads = [threading.Thread(target=worker, args=(b,)) for b in seats]
        for t in threads:
            t.start()
        time.sleep(dispatch_secs * 2 + 0.3)
        stop.set()
        for t in threads:
            t.join(timeout=2)
        return serves

    def test_batches_multiple_tags_into_one_serve(self):
        # three tags for ONE seat before it serves -> a SINGLE delivery with all three (not 3 turns)
        serves = self._serves(["a"], {"a": ["do A", "also B", "and C"]})
        a = [s for s in serves if s[0] == "a"]
        self.assertEqual(len(a), 1, "tags were not batched into one delivery")
        delivered = "\n".join(a[0][1])
        for t in ("do A", "also B", "and C"):
            self.assertIn(t, delivered)

    def test_parallel_across_bots(self):
        # two seats each tagged must serve concurrently (true parallelism)
        serves = self._serves(["a", "b"], {"a": ["x"], "b": ["y"]})
        a = next(s for s in serves if s[0] == "a"); b = next(s for s in serves if s[0] == "b")
        self.assertTrue(a[2] < b[3] and b[2] < a[3], "seats a and b did not run concurrently")


class ThreadStore(unittest.TestCase):
    """Persistent threads (channels): the log + per-bot read-pointers live on disk, so the
    conversation survives the anvil disconnecting AND a seat that wasn't caught up isn't lost —
    it stays UNREAD and gets the backlog when next tagged (the 'fall out of the loop' fix)."""

    def setUp(self):
        import shutil  # noqa
        self.d = tempfile.mkdtemp(prefix="pds-threads-")
        self._orig, anvil.THREADS_DIR = anvil.THREADS_DIR, self.d

    def tearDown(self):
        import shutil
        anvil.THREADS_DIR = self._orig
        shutil.rmtree(self.d, ignore_errors=True)

    def test_append_and_resume(self):
        anvil.thread_append("paper", "Steve -> @brontes: do A")
        anvil.thread_append("paper", "brontes: did A")
        msgs, reads = anvil.thread_load("paper")        # a fresh "session" reloads from disk
        self.assertEqual(msgs, ["Steve -> @brontes: do A", "brontes: did A"])
        self.assertEqual(reads, {})

    def test_read_pointers_persist_and_fallout_fix(self):
        for i in range(4):
            anvil.thread_append("paper", "msg%d" % i)
        anvil.thread_save_reads("paper", {"brontes": 4, "steropes": 1})   # steropes fell out at 1
        msgs, reads = anvil.thread_load("paper")        # disconnect + reopen -> pointers survive
        self.assertEqual(len(msgs), 4)
        self.assertEqual(reads, {"brontes": 4, "steropes": 1})
        # run_firey's resume rule: returning seat keeps its pointer; a NEW seat joins fresh (len)
        seen = {b: reads.get(b, len(msgs)) for b in ("brontes", "steropes", "arges")}
        self.assertEqual(seen, {"brontes": 4, "steropes": 1, "arges": 4})

    def test_thread_list(self):
        anvil.thread_append("alpha", "x")
        anvil.thread_append("beta", "y"); anvil.thread_append("beta", "z")
        self.assertEqual(anvil.thread_list(), [("alpha", 1), ("beta", 2)])


if __name__ == "__main__":
    unittest.main()
