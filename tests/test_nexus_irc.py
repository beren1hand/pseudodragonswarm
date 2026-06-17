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
    anvil.dispatch = lambda bot, prompt, timeout=None: "disk is 42%% used, all green {OVER}"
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
    anvil.dispatch = lambda bot, prompt, timeout=None: "(silence)"   # pds-session-ask exit 3 -> "(silence)"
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


def main():
    for fn in (test_thread_name, test_no_bot_to_bot, test_dispatch_tags_seat,
               test_no_target_is_a_reminder, test_everyone_broadcast,
               test_thread_persistence_and_catchup, test_worker_posts_reply_under_bot_nick,
               test_worker_handles_dead_session_gracefully):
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
