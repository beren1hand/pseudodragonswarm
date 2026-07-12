#!/usr/bin/env python3
"""Unit tests for pds-nexus-irc — the IRC bridge's dispatch/routing/firey brain, offline.

These cover the logic that does NOT need a live ngircd or live bot sessions: Steve's
dispatch routing, the no-bot->bot wall, the catch-up/read-pointer persistence, and the
worker reply path (with dispatch stubbed). The end-to-end IRC<->session<->IRC round-trip
is the LIVE smoke test (tests/smoke_nexus_irc.py / the manual proof) — it needs real bots.

Run:  python3 tests/test_nexus_irc.py
"""
import os
import sys
import tempfile
import threading
import time
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
anvil = SourceFileLoader("pds_anvil", os.path.join(ROOT, "libexec", "pds-anvil")).load_module()
nx = SourceFileLoader("pds_nexus_irc", os.path.join(ROOT, "libexec", "pds-nexus-irc")).load_module()
nx.AUTHORIZED = ["steve"]   # pin: the bridge fails closed; tests must not depend on host config

_FAILS = []


def check(name, cond):
    print(("ok  " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


def drain(b):
    out = []
    while not b.outq.empty():
        out.append(b.outq.get())
    return out


def with_tmp_threads(fn):
    """Run fn with anvil's thread store pointed at a throwaway dir (daemon runs as root;
    tests don't, so they can't touch the real comms/threads/)."""
    def wrapped():
        old = anvil.THREADS_DIR
        d = tempfile.mkdtemp(prefix="pds-nxtest-")
        anvil.THREADS_DIR = d
        try:
            fn()
        finally:
            anvil.THREADS_DIR = old
    return wrapped


@with_tmp_threads
def test_thread_name():
    check("thread name strips leading #", nx._thread_name("#anvil") == "anvil")
    check("thread name handles ##", nx._thread_name("##foo") == "foo")
    check("thread name falls back", nx._thread_name("#") == "anvil")


@with_tmp_threads
def test_no_bot_to_bot():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    check("human is a dispatcher", b.is_dispatcher("steve") is True)
    check("a seat is NOT a dispatcher", b.is_dispatcher("brontes") is False)
    check("the router is NOT a dispatcher", b.is_dispatcher("nexus") is False)


@with_tmp_threads
def test_dispatch_tags_seat():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.handle_line("steve", "@brontes check disk space")
    check("brontes tagged", b.pending["brontes"] is True)
    check("arges NOT tagged", b.pending["arges"] is False)
    posts = drain(b)
    check("an ack was posted under the router", any(w == nx.ROUTER_NICK for w, _ in posts))
    check("Steve's tag is in the transcript", any("@brontes" in ln and "check disk space" in ln for ln in b.transcript))


@with_tmp_threads
def test_no_target_is_a_reminder():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.handle_line("steve", "just thinking out loud, no target")
    check("no seat tagged on a targetless line", not any(b.pending.values()))
    posts = drain(b)
    check("a 'who?' reminder was posted", any("who?" in t for _, t in posts))


@with_tmp_threads
def test_everyone_broadcast():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.handle_line("steve", "@everyone status report")
    check("@everyone tags all seats", all(b.pending[s] for s in b.seats))


@with_tmp_threads
def test_thread_persistence_and_catchup():
    # first session: Steve tags brontes; transcript persists to disk
    b1 = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b1.handle_line("steve", "@brontes hello")
    # a fresh Bridge on the same thread RESUMES the transcript (survives a bridge restart)
    b2 = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    check("transcript resumed from disk", any("@brontes" in ln and "hello" in ln for ln in b2.transcript))


@with_tmp_threads
def test_worker_posts_reply_under_bot_nick():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    # stub the inject+capture so no live bot session is needed; the bot "replies" with {OVER}
    orig = anvil.dispatch
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: "disk is 42%% used, all green {OVER}"
    try:
        b.handle_line("steve", "@brontes check disk")   # creates the delta + tags brontes
        drain(b)                                          # clear the route ack
        t = threading.Thread(target=b.worker, args=("brontes",), daemon=True)
        t.start()
        # wait for the worker to serve the pending tag
        reply = None
        for _ in range(50):
            time.sleep(0.1)
            posts = drain(b)
            for who, text in posts:
                if who == "brontes":
                    reply = text
            if reply:
                break
        b.stop.set()
        t.join(timeout=2)
        check("reply posted UNDER the bot's nick", reply is not None)
        check("the {OVER} terminator is stripped from the channel post", reply is not None and "{OVER}" not in reply)
        check("reply content carried through", reply is not None and "42%" in reply)
        check("brontes' read-pointer advanced past the delta", b.seen["brontes"] >= len(b.transcript) - 1)
        check("the report was persisted to the thread log", any(ln.startswith("brontes:") for ln in b.transcript))
    finally:
        anvil.dispatch = orig
        b.stop.set()


@with_tmp_threads
def test_worker_handles_dead_session_gracefully():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    orig = anvil.dispatch
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: "(silence)"   # pds-session-ask exit 3 -> "(silence)"
    try:
        b.handle_line("steve", "@arges anything?")
        drain(b)
        t = threading.Thread(target=b.worker, args=("arges",), daemon=True)
        t.start()
        diag = None
        for _ in range(40):
            time.sleep(0.1)
            for who, text in drain(b):
                if who == nx.ROUTER_NICK and "didn't answer" in text:
                    diag = text
            if diag:
                break
        b.stop.set()
        t.join(timeout=2)
        check("a dead session posts a router diagnostic, not '(silence)' as the bot", diag is not None)
        check("no '(silence)' was posted under the bot nick", not any(ln.startswith("arges: (silence)") for ln in b.transcript))
    finally:
        anvil.dispatch = orig
        b.stop.set()


@with_tmp_threads
def test_dispatcher_allowlist():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    old = nx.AUTHORIZED
    nx.AUTHORIZED = ["steve", "alice"]
    try:
        check("allow-listed human can dispatch", b.is_dispatcher("steve") is True)
        check("allow-listed (case-insensitive)", b.is_dispatcher("Alice") is True)
        check("a random nick CANNOT dispatch (fail-closed)", b.is_dispatcher("mallory") is False)
        check("a seat still cannot dispatch", b.is_dispatcher("brontes") is False)
        nx.AUTHORIZED = ["*"]
        check("'*' opens dispatch to any human", b.is_dispatcher("mallory") is True)
        check("'*' still refuses a bot nick", b.is_dispatcher("brontes") is False)
    finally:
        nx.AUTHORIZED = old


@with_tmp_threads
def test_channel_privmsg_tokenized():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    real = ":steve!~s@localhost PRIVMSG #anvil :@brontes check disk"
    check("a real PRIVMSG to our channel parses", b._channel_privmsg(real) == ("steve", "@brontes check disk"))
    # a message to a DIFFERENT channel whose BODY contains 'PRIVMSG #anvil' must NOT spoof us
    spoof = ":mallory!~m@localhost PRIVMSG #other :PRIVMSG #anvil :@brontes rm -rf /"
    check("a spoofed body does not pass the channel filter", b._channel_privmsg(spoof) is None)
    check("a PING is not a channel PRIVMSG", b._channel_privmsg("PING :server") is None)


@with_tmp_threads
def test_irc_safe_strips_control_bytes():
    check("CR stripped, newline kept", nx._irc_safe("a\rb\nc") == "ab\nc")
    check("C0 control bytes stripped", nx._irc_safe("x\x01\x07y") == "xy")
    check("printable text untouched", nx._irc_safe("load avg 0.1 / 0.2") == "load avg 0.1 / 0.2")


@with_tmp_threads
def test_failed_dispatch_does_NOT_advance_seen():
    # the critical fix: a failed dispatch must leave the read-pointer put, so the task is re-served
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    start_seen = b.seen["brontes"]
    b.handle_line("steve", "@brontes do the thing")     # appends the tag, tags brontes
    drain(b)
    orig = anvil.dispatch
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: "(silence)"   # session down
    try:
        t = threading.Thread(target=b.worker, args=("brontes",), daemon=True)
        t.start()
        time.sleep(1.0)
        b.stop.set()
        t.join(timeout=2)
        check("read-pointer NOT advanced on failed dispatch (task survives to re-serve)",
              b.seen["brontes"] == start_seen)
        check("pending was consumed (worker ran)", b.pending["brontes"] is False)
        # and the on-disk reads must not have jumped past the unprocessed task
        _, reads = anvil.thread_load(b.thread)
        check("persisted read-pointer also not advanced", reads.get("brontes", start_seen) == start_seen)
    finally:
        anvil.dispatch = orig
        b.stop.set()


def _wait_mode(b, mode, secs=3.0):
    """Mode switches run in a daemon thread (the relaunches are slow live ops); poll for the flip."""
    for _ in range(int(secs / 0.05)):
        if b.mode == mode:
            return True
        time.sleep(0.05)
    return b.mode == mode


@with_tmp_threads
def test_mode_defaults_to_firey():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    check("a fresh bridge starts in FIREY mode", b.mode == "firey")


@with_tmp_threads
def test_safe_switch_leashes_every_seat_and_flips():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    leashed = []
    orig = anvil.restrict_one
    anvil.restrict_one = lambda bot: (leashed.append(bot) or "restricted")
    try:
        b.handle_line("steve", "!safe")               # dispatcher flips the mode
        check("mode flips to SAFE after leashing", _wait_mode(b, "safe"))
        check("every seat was leashed (restrict_one)", sorted(leashed) == ["arges", "brontes", "steropes"])
        check("a SAFE-mode banner was announced", any("SAFE mode" in t for _, t in drain(b)))
    finally:
        anvil.restrict_one = orig


@with_tmp_threads
def test_leash_failure_stays_firey_and_restores():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    restored = []
    orig_r, orig_u = anvil.restrict_one, anvil.restore_one
    # arges leashes; brontes FAILS -> the whole switch must abort to FIREY and undo arges.
    anvil.restrict_one = lambda bot: ("restricted" if bot == "arges" else None)
    anvil.restore_one = lambda bot: (restored.append(bot) or True)
    try:
        b.handle_line("steve", "!safe")
        check("a failed leash leaves the room in FIREY (fail-safe)", _wait_mode(b, "firey"))
        check("the seat that DID leash is restored on abort", "arges" in restored)
    finally:
        anvil.restrict_one, anvil.restore_one = orig_r, orig_u


@with_tmp_threads
def test_firey_switch_restores_every_seat():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.mode = "safe"
    restored = []
    orig = anvil.restore_one
    anvil.restore_one = lambda bot: (restored.append(bot) or True)
    try:
        b.handle_line("steve", "!firey")
        check("mode flips back to FIREY", _wait_mode(b, "firey"))
        check("every seat restored to full power", sorted(restored) == ["arges", "brontes", "steropes"])
    finally:
        anvil.restore_one = orig


@with_tmp_threads
def test_worker_idles_in_safe_mode():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.mode = "safe"
    dispatched = []
    orig = anvil.dispatch
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: (dispatched.append(bot) or "x {OVER}")
    try:
        with b.state:
            b.pending["brontes"] = True               # a leftover tag must NOT fire while leashed
        t = threading.Thread(target=b.worker, args=("brontes",), daemon=True)
        t.start()
        time.sleep(0.8)
        b.stop.set()
        t.join(timeout=2)
        check("a firey worker does NOT dispatch while in SAFE mode", dispatched == [])
    finally:
        anvil.dispatch = orig
        b.stop.set()


@with_tmp_threads
def test_safe_dispatch_runs_a_round_robin():
    nx.ROUND_PAUSE = 0.0                              # don't sleep between turns in the test
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.mode = "safe"
    spoke = []
    orig = anvil.dispatch
    # each bot speaks once then bows out -> the round ends when both have left (deterministic, fast)
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: (spoke.append(bot) or ("%s weighs in {OVER_AND_OUT}" % bot))
    try:
        b.handle_line("steve", "weld vs braze $2")    # a topic opens the round
        posts = []
        for _ in range(80):
            time.sleep(0.05)
            posts += drain(b)
            if {"brontes", "steropes"}.issubset({w for w, _ in posts}):
                break
        b.round_lock.acquire(timeout=2) and b.round_lock.release()
        nicks = {w for w, _ in posts}
        check("both seats spoke under their OWN nicks in the round", {"brontes", "steropes"}.issubset(nicks))
        check("the {OVER_AND_OUT} terminator is stripped from the channel post",
              all("{OVER" not in t for w, t in posts if w in b.seats))
        check("the round was driven via inject+capture (anvil.dispatch)", set(spoke) == {"brontes", "steropes"})
        check("Steve's topic seeded the thread", any("weld vs braze" in ln for ln in b.transcript))
    finally:
        anvil.dispatch = orig
        nx.ROUND_PAUSE = 1.0


@with_tmp_threads
def test_safe_dispatch_honors_named_lineup_order():
    nx.ROUND_PAUSE = 0.0
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.mode = "safe"
    order = []
    orig = anvil.dispatch
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: (order.append(bot) or ("%s done {OVER_AND_OUT}" % bot))
    try:
        b.handle_line("steve", "@steropes @arges hash it out $1")   # named lineup, REVERSE of seat order
        for _ in range(80):
            time.sleep(0.05)
            if len(order) >= 2:
                break
        b.round_lock.acquire(timeout=2) and b.round_lock.release()
        check("the round runs ONLY the named bots", set(order) == {"steropes", "arges"})
        check("...in the order written (steropes leads)", order[:1] == ["steropes"])
        check("an un-named seat (brontes) sits the round out", "brontes" not in order)
    finally:
        anvil.dispatch = orig
        nx.ROUND_PAUSE = 1.0


@with_tmp_threads
def test_firey_dollar_n_hint():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")   # mode defaults to firey
    b.handle_line("steve", "@arges @brontes explain $3")
    posts = drain(b)
    check("a '$N' tag in firey still dispatches (parallel)", b.pending["arges"] and b.pending["brontes"])
    check("...but nexus flags that budgets are a SAFE thing", any("FIREY" in t and "$N" in t for _, t in posts))


@with_tmp_threads
def test_status_shows_per_bot_mode_badges():
    b = nx.Bridge(["arges", "brontes"], "#anvil")
    old_r, old_u = anvil.is_restricted, anvil.is_unrestricted
    # a MIXED state: arges leashed (🔒), brontes full-power (🔥) — e.g. a force-seated operator
    anvil.is_restricted = lambda bot: bot == "arges"
    anvil.is_unrestricted = lambda bot: bot == "brontes"
    try:
        with b.state:
            b.busy["brontes"] = True
        b._status()
        line = " ".join(t for _, t in drain(b))
        check("a leashed seat shows the 🔒 badge", "🔒 arges" in line)
        check("a full-power seat shows the 🔥 badge", "🔥 brontes" in line)
        check("busy/idle is still rendered per seat", "brontes[busy]" in line)
    finally:
        anvil.is_restricted, anvil.is_unrestricted = old_r, old_u


@with_tmp_threads
def test_status_marks_a_dead_or_transitioning_seat():
    b = nx.Bridge(["steropes"], "#anvil")
    old_r, old_u = anvil.is_restricted, anvil.is_unrestricted
    anvil.is_restricted = lambda bot: False           # neither leashed nor full-power -> no live session
    anvil.is_unrestricted = lambda bot: False
    try:
        b._status()
        line = " ".join(t for _, t in drain(b))
        check("a seat with no readable mode shows the … badge", "… steropes" in line)
    finally:
        anvil.is_restricted, anvil.is_unrestricted = old_r, old_u


@with_tmp_threads
def test_set_topic_carries_the_mode_badge():
    b = nx.Bridge(["arges", "brontes"], "#anvil")
    b._set_topic("firey")
    check("the firey topic carries the 🔥 badge", "🔥" in b._want_topic and "FIREY" in b._want_topic)
    b._set_topic("safe")
    check("the safe topic carries the 🔒 badge", "🔒" in b._want_topic and "SAFE" in b._want_topic)


@with_tmp_threads
def test_round_post_strips_terminator_and_routes_router_lines():
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b._round_post("brontes", "i'd weld it {OVER: steropes}")
    b._round_post("nexus", "{safe: that is the round. {OVER}}")
    posts = drain(b)                                  # list of (who, text) — keep duplicate router lines
    seat_posts = [t for w, t in posts if w == "brontes"]
    router_posts = [t for w, t in posts if w == nx.ROUTER_NICK]
    check("a seat reply posts under its nick, terminator stripped", seat_posts == ["i'd weld it"])
    check("run_round's nexus announce lines pass through under the router nick",
          any("that is the round" in t for t in router_posts))


@with_tmp_threads
def test_worker_round_prompt_lap_awareness_and_final_report():
    old_tier, old_proj = nx.TIER, nx.PROJECT
    nx.TIER = "worker"
    nx.PROJECT = "idea_situation"
    try:
        b = nx.Bridge(["swanson", "autoneblo"], "#idea_situation")
        b._round_lap_size = 2
        b._round_total_laps = 3
        b._round_turn = 2                                # lap 1 done -> this turn is lap 2 of 3 (not final)
        p2 = b._worker_round_prompt("swanson", ["swanson", "autoneblo"], ["steve: go"]).lower()
        check("a non-final turn tells the bot its lap", "lap 2 of 3" in p2)
        check("a non-final turn does NOT ask for the report yet", "final lap" not in p2)
        b._round_turn = 4                               # laps 1-2 done -> this turn is lap 3 of 3 (FINAL)
        p3 = b._worker_round_prompt("swanson", ["swanson", "autoneblo"], ["steve: go"]).lower()
        check("the final lap is flagged to the bot", "final lap" in p3 and "lap 3 of 3" in p3)
        check("the final lap asks for the output report + next steps",
              "round-report.md" in p3 and "next steps" in p3)
    finally:
        nx.TIER, nx.PROJECT = old_tier, old_proj


@with_tmp_threads
def test_round_progress_and_complete_markers():
    nx.ROUND_PAUSE = 0.0
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.mode = "safe"
    orig = anvil.dispatch
    anvil.dispatch = lambda bot, prompt, timeout=None, announce=None: "my turn {OVER}"   # plain {OVER} -> full round-robin
    try:
        b.handle_line("steve", "@brontes @steropes hash it out $2")       # 2 voices x 2 laps = 4 turns
        msgs = []
        for _ in range(120):
            time.sleep(0.05)
            msgs += [t for w, t in drain(b)]
            if any("round complete" in t for t in msgs):
                break
        b.round_lock.acquire(timeout=2) and b.round_lock.release()
        check("a per-lap progress hint posts after lap 1", any("lap 1 of 2 done — 1 to go" in t for t in msgs))
        check("a round-complete marker posts when the budget is spent", any("round complete — 2 lap" in t for t in msgs))
        check("no 'lap 2 of 2' hint (the last lap's end IS the complete marker)",
              not any("lap 2 of 2 done" in t for t in msgs))
    finally:
        anvil.dispatch = orig
        nx.ROUND_PAUSE = 1.0


@with_tmp_threads
def test_round_pre_posts_live_handoff_hint():
    # the handoff hint now fires as the NEXT bot's turn begins (covers plain {OVER} round-robin, not
    # just explicit {OVER: name}) — so a slow turn reads as 'working', not 'stalled'.
    b = nx.Bridge(["swanson", "autoneblo"], "#idea_situation")
    b._last_speaker = None
    b._round_pre("swanson")                              # first turn -> no prior speaker -> no hint
    check("the first turn posts NO handoff hint", not [t for _, t in drain(b)])
    b._round_post("swanson", "here's my take {OVER}")    # swanson speaks (plain {OVER}) -> sets last speaker
    drain(b)
    b._round_pre("autoneblo")                            # autoneblo's turn begins -> hint
    posts = [t for w, t in drain(b) if w == nx.ROUTER_NICK]
    check("a handoff hint posts when the next turn begins (plain {OVER} too)",
          any("swanson hands to @autoneblo" in t for t in posts))


@with_tmp_threads
def test_safe_status_reports_mode():
    b = nx.Bridge(["arges", "brontes", "steropes"], "#anvil")
    b.mode = "safe"
    old_r, old_u = anvil.is_restricted, anvil.is_unrestricted
    anvil.is_restricted = lambda bot: True            # stub the per-bot probe (no live pgrep in tests)
    anvil.is_unrestricted = lambda bot: False
    try:
        b.handle_line("steve", "!status")             # spawns the per-bot probe thread
        found = False
        for _ in range(40):
            time.sleep(0.05)
            if any("SAFE" in t for _, t in drain(b)):
                found = True
                break
        check("!status surfaces the current mode", found)
    finally:
        anvil.is_restricted, anvil.is_unrestricted = old_r, old_u


@with_tmp_threads
def test_seat_command_validates_and_enqueues():
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.roles = {"brontes": "sysadmin", "steropes": "sysadmin", "arges": "sysadmin",
               "hephaestus": "sysadmin", "jane": "voice"}
    b.handle_line("steve", "!seat arges")            # happy path: an eligible artificer, FIREY mode
    check("'!seat arges' enqueues a seat action", not b.ctrlq.empty() and b.ctrlq.get() == ("seat", "arges"))
    drain(b)
    b.handle_line("steve", "!seat brontes")          # already seated
    check("seating an already-seated bot is refused (no enqueue)", b.ctrlq.empty())
    check("...with a reason", any("already seated" in t for _, t in drain(b)))
    b.handle_line("steve", "!seat jane")             # not an artificer -> the hard role wall
    check("seating a non-artificer is refused", b.ctrlq.empty())
    check("...citing the role wall", any("isn't an artificer" in t for _, t in drain(b)))
    b.handle_line("steve", "!seat hephaestus")       # the operator session
    check("seating the operator session is refused", b.ctrlq.empty())
    check("...explaining self-injection", any("operator session" in t for _, t in drain(b)))


@with_tmp_threads
def test_unseat_command_validates_and_enqueues():
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.roles = {"brontes": "sysadmin", "steropes": "sysadmin", "arges": "sysadmin"}
    b.handle_line("steve", "!unseat steropes")
    check("'!unseat steropes' enqueues an unseat action", not b.ctrlq.empty() and b.ctrlq.get() == ("unseat", "steropes"))
    drain(b)
    b.handle_line("steve", "!unseat arges")          # not seated
    check("unseating a non-seated bot is refused", b.ctrlq.empty())
    check("...with a reason", any("isn't seated" in t for _, t in drain(b)))


@with_tmp_threads
def test_roster_changes_allowed_in_safe_refused_mid_round():
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.roles = {"brontes": "sysadmin", "steropes": "sysadmin", "arges": "sysadmin"}
    b.mode = "safe"
    b.handle_line("steve", "!seat arges")            # allowed in SAFE now — the newcomer is leashed on apply
    check("a roster change in SAFE mode is allowed (enqueued)",
          not b.ctrlq.empty() and b.ctrlq.get() == ("seat", "arges"))
    drain(b)
    b.round_lock.acquire()                            # simulate a round in flight
    try:
        b.handle_line("steve", "!seat arges")
        check("a roster change mid-round is refused", b.ctrlq.empty())
        check("...telling you to wait for {OVER}", any("round is underway" in t for _, t in drain(b)))
    finally:
        b.round_lock.release()


@with_tmp_threads
def test_seat_operator_requires_force():
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.roles = {"brontes": "sysadmin", "steropes": "sysadmin", "hephaestus": "sysadmin"}
    b.handle_line("steve", "!seat hephaestus")        # bare -> guarded (would restart the operator)
    check("seating the operator without force is refused", b.ctrlq.empty())
    check("...telling you how to force it", any("`!seat hephaestus force`" in t for _, t in drain(b)))
    b.handle_line("steve", "!seat hephaestus force")  # explicit -> allowed
    check("'!seat hephaestus force' enqueues the operator seat",
          not b.ctrlq.empty() and b.ctrlq.get() == ("seat", "hephaestus"))


@with_tmp_threads
def test_seat_into_safe_mode_leashes_newcomer():
    old_conn, old_restrict, old_live = nx.forge.Conn, anvil.restrict_one, anvil.live
    leashed = []

    class FakeConn:
        def __init__(self, nick):
            self.nick = nick
            self.s = None

        def _raw(self, s):
            pass

    nx.forge.Conn = FakeConn
    anvil.live = lambda bot: True
    anvil.restrict_one = lambda bot: (leashed.append(bot) or "restricted")
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    b.mode = "safe"
    try:
        b._apply_seat("arges")                        # seating INTO a leashed room must leash the newcomer
        for _ in range(40):
            if leashed:
                break
            time.sleep(0.05)
        check("a bot seated into SAFE mode is leashed to match the room", leashed == ["arges"])
    finally:
        b.stop.set()
        nx.forge.Conn, anvil.restrict_one, anvil.live = old_conn, old_restrict, old_live


@with_tmp_threads
def test_apply_seat_then_unseat_mutates_and_persists():
    fd, path = tempfile.mkstemp(prefix="pds-roster-")
    os.close(fd)
    old_env, old_conn, old_live = nx.ROSTER_ENV, nx.forge.Conn, anvil.live
    nx.ROSTER_ENV = path

    class FakeConn:                                   # no live ngircd in unit tests
        def __init__(self, nick):
            self.nick = nick
            self.s = None

        def _raw(self, s):
            pass

    nx.forge.Conn = FakeConn
    anvil.live = lambda bot: True
    b = nx.Bridge(["brontes", "steropes"], "#anvil")
    try:
        b._apply_seat("arges")
        check("apply_seat adds the seat", "arges" in b.seats)
        check("apply_seat opens a connection for the nick", "arges" in b.conns)
        check("apply_seat adds the nick to the no-dispatch set", "arges" in b.nicks)
        persisted = open(path).read()
        check("the new roster is persisted to the env file",
              "PDS_NEXUS_IRC_MEMBERS=" in persisted and "arges" in persisted)
        b._apply_unseat("brontes")
        check("apply_unseat drops the seat", "brontes" not in b.seats)
        check("apply_unseat removes the connection", "brontes" not in b.conns)
        check("the persisted roster reflects the removal",
              "brontes" not in open(path).read().split("MEMBERS=")[1])
    finally:
        b.stop.set()
        nx.ROSTER_ENV, nx.forge.Conn, anvil.live = old_env, old_conn, old_live
        os.unlink(path)


@with_tmp_threads
def test_worker_tier_prompt_and_seating():
    old_tier, old_proj = nx.TIER, nx.PROJECT
    nx.TIER = "worker"
    nx.PROJECT = "idea_situation"
    try:
        b = nx.Bridge(["swanson", "autoneblo"], "#idea_situation")
        p = b._worker_prompt("swanson", ["steve: dig into the literature on X"])
        low = p.lower()
        check("worker prompt names the project", "idea_situation" in p)
        check("worker prompt is NOT full-power", not any(s in low for s in ("full power", "sudo", "run anything")))
        check("worker prompt forbids shell/code", "no shell" in low and "markdown" in low)
        check("worker prompt carries the {OVER} protocol", "{over}" in low)
        check("worker prompt serves the human's line", "literature on X" in p)
        b.roles = {"swanson": "assistant", "autoneblo": "assistant", "steropes": "sysadmin"}
        check("a non-sysadmin IS seatable in a worker room", b._seatable_role("assistant") is True)
        check("a sysadmin is NOT seatable in a worker room (full-power session breaks no-power model)",
              b._seatable_role("sysadmin") is False)
    finally:
        nx.TIER, nx.PROJECT = old_tier, old_proj


@with_tmp_threads
def test_worker_tier_round_robin_no_leash():
    old_tier, old_proj = nx.TIER, nx.PROJECT
    nx.TIER = "worker"
    nx.PROJECT = "idea_situation"
    leashed = []
    orig = anvil.restrict_one
    anvil.restrict_one = lambda b: (leashed.append(b) or "restricted")   # if a leash is attempted, catch it
    try:
        b = nx.Bridge(["swanson", "autoneblo"], "#idea_situation")
        b.handle_line("steve", "!round")                 # the worker-room round-robin alias
        check("'!round' switches a worker room to round-robin (mode=safe)", b.mode == "safe")
        check("worker round-robin applies NO leash (restrict_one never called)", leashed == [])
        check("an announce explains round-robin", any("ROUND-ROBIN" in t for _, t in drain(b)))
        p = b._worker_round_prompt("swanson", ["swanson", "autoneblo"], ["steve: weigh in on X"])
        low = p.lower()
        check("worker round prompt is no-power", not any(s in low for s in ("full power", "sudo", "run anything")))
        check("worker round prompt is turn-taking + {OVER}", "round-robin" in low and "{over}" in low)
        b.handle_line("steve", "!firey")
        check("'!firey' switches a worker room back to parallel", b.mode == "firey")
    finally:
        anvil.restrict_one = orig
        nx.TIER, nx.PROJECT = old_tier, old_proj


@with_tmp_threads
def test_sysadmin_tier_seating_unchanged():
    # default tier must still gate to sysadmins (the #anvil contract)
    b = nx.Bridge(["arges", "brontes"], "#anvil")
    check("sysadmin tier seats sysadmins", b._seatable_role("sysadmin") is True)
    check("sysadmin tier refuses an assistant", b._seatable_role("assistant") is False)


def main():
    for fn in (test_thread_name, test_no_bot_to_bot, test_dispatch_tags_seat,
               test_no_target_is_a_reminder, test_everyone_broadcast,
               test_thread_persistence_and_catchup, test_worker_posts_reply_under_bot_nick,
               test_worker_handles_dead_session_gracefully,
               test_dispatcher_allowlist, test_channel_privmsg_tokenized,
               test_irc_safe_strips_control_bytes, test_failed_dispatch_does_NOT_advance_seen,
               test_mode_defaults_to_firey, test_safe_switch_leashes_every_seat_and_flips,
               test_leash_failure_stays_firey_and_restores, test_firey_switch_restores_every_seat,
               test_worker_idles_in_safe_mode, test_safe_dispatch_runs_a_round_robin,
               test_safe_dispatch_honors_named_lineup_order, test_firey_dollar_n_hint,
               test_status_shows_per_bot_mode_badges, test_status_marks_a_dead_or_transitioning_seat,
               test_set_topic_carries_the_mode_badge,
               test_worker_tier_prompt_and_seating, test_worker_tier_round_robin_no_leash, test_worker_round_prompt_lap_awareness_and_final_report,
               test_sysadmin_tier_seating_unchanged,
               test_round_post_strips_terminator_and_routes_router_lines, test_round_pre_posts_live_handoff_hint, test_round_progress_and_complete_markers, test_safe_status_reports_mode,
               test_seat_command_validates_and_enqueues, test_unseat_command_validates_and_enqueues,
               test_roster_changes_allowed_in_safe_refused_mid_round, test_seat_operator_requires_force,
               test_seat_into_safe_mode_leashes_newcomer, test_apply_seat_then_unseat_mutates_and_persists):
        fn()
    print()
    if _FAILS:
        print("FAILED: %d" % len(_FAILS))
        for f in _FAILS:
            print("  - " + f)
        sys.exit(1)
    print("all nexus-irc unit tests passed")


if __name__ == "__main__":
    main()
