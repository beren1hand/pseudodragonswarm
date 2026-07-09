#!/usr/bin/env python3
"""Unit tests for pds-symposium — the conversation bridge's routing/turn logic, offline.

These cover the logic that needs no live ngircd or live voices: the floor gate, the human-line ->
round path, lineup routing (@voice / $N), the {OVER} strip, and the conversation prompt's no-power
framing. The voices are stubbed (forge.say_bot); the live IRC<->voice round-trip is the smoke test,
and it needs real, responsive bots (sangha/chalmers stood up clean — arges's lane).

Run:  python3 tests/test_symposium.py
"""
import os
import sys
import tempfile
import threading
import time
from importlib.machinery import SourceFileLoader

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
sym = SourceFileLoader("pds_symposium", os.path.join(ROOT, "libexec", "pds-symposium")).load_module()
sym.AUTHORIZED = ["steve"]  # pin: the bridge fails closed; tests must not depend on host config
anvil = sym.anvil
forge = sym.forge

_FAILS = []


def check(name, cond):
    print(("ok  " if cond else "FAIL ") + name)
    if not cond:
        _FAILS.append(name)


def drain(s):
    out = []
    while not s.outq.empty():
        out.append(s.outq.get())
    return out


def with_tmp_threads(fn):
    def wrapped():
        old = anvil.THREADS_DIR
        d = tempfile.mkdtemp(prefix="pds-symtest-")
        anvil.THREADS_DIR = d
        try:
            fn()
        finally:
            anvil.THREADS_DIR = old
    return wrapped


@with_tmp_threads
def test_thread_name_and_irc_safe():
    check("thread name strips leading #", sym._thread_name("#symposium") == "symposium")
    check("thread name falls back", sym._thread_name("#") == "symposium")
    check("CR stripped, newline kept", sym._irc_safe("a\rb\nc") == "ab\nc")
    check("C0 control bytes stripped", sym._irc_safe("x\x01\x07y") == "xy")


@with_tmp_threads
def test_floor_gate_is_token_cost_not_power():
    s = sym.Symposium(["sangha", "chalmers"], "#symposium")
    old = sym.AUTHORIZED
    sym.AUTHORIZED = ["steve", "alice"]
    try:
        check("an allow-listed human may take the floor", s.may_speak("steve") is True)
        check("case-insensitive", s.may_speak("Alice") is True)
        check("a random nick may NOT (fail-closed)", s.may_speak("rando") is False)
        check("a voice never triggers a round", s.may_speak("sangha") is False)
        sym.AUTHORIZED = ["*"]
        check("'*' opens the floor to anyone", s.may_speak("rando") is True)
        check("'*' still excludes a voice", s.may_speak("sangha") is False)
    finally:
        sym.AUTHORIZED = old


@with_tmp_threads
def test_human_line_opens_a_round_voices_respond_under_their_nicks():
    sym.ROUND_PAUSE = 0.0
    s = sym.Symposium(["sangha", "chalmers"], "#symposium")
    spoke = []
    orig = forge.say_bot
    forge.say_bot = lambda bot, prompt: (spoke.append(bot) or ("a view from %s {OVER}" % bot))
    try:
        s.on_human("steve", "is the self an illusion?")
        posts = []
        for _ in range(80):
            time.sleep(0.05)
            posts += drain(s)
            if {"sangha", "chalmers"}.issubset({w for w, _ in posts}):
                break
        s.round_lock.acquire(timeout=2) and s.round_lock.release()
        nicks = {w for w, _ in posts}
        check("both voices spoke, each under its OWN nick", {"sangha", "chalmers"}.issubset(nicks))
        check("the {OVER} terminator is stripped from the channel post",
              all("{OVER" not in t for w, t in posts if w in s.voices))
        check("Steve's line seeded the shared thread", any("is the self an illusion" in ln for ln in s.transcript))
        check("each voice was reached via pds say (forge.say_bot)", set(spoke) == {"sangha", "chalmers"})
    finally:
        forge.say_bot = orig
        sym.ROUND_PAUSE = 1.0


@with_tmp_threads
def test_addressing_one_voice_with_at_mention():
    sym.ROUND_PAUSE = 0.0
    s = sym.Symposium(["sangha", "chalmers"], "#symposium")
    spoke = []
    orig = forge.say_bot
    forge.say_bot = lambda bot, prompt: (spoke.append(bot) or "noted {OVER}")
    try:
        s.on_human("steve", "@sangha just you — what is mindfulness?")
        for _ in range(80):
            time.sleep(0.05)
            if spoke:
                break
        s.round_lock.acquire(timeout=2) and s.round_lock.release()
        check("only the addressed voice responds", spoke == ["sangha"])
    finally:
        forge.say_bot = orig
        sym.ROUND_PAUSE = 1.0


@with_tmp_threads
def test_post_turn_strips_terminator_and_routes_chair_lines():
    s = sym.Symposium(["sangha", "chalmers"], "#symposium")
    s._post_turn("sangha", "emptiness is also form {OVER: chalmers}")
    s._post_turn("chair", "(a meta line)")
    posts = drain(s)
    voice = [t for w, t in posts if w == "sangha"]
    chair = [t for w, t in posts if w == sym.ROUTER_NICK]
    check("a voice reply posts under its nick, terminator stripped", voice == ["emptiness is also form"])
    check("an {OVER: name} is surfaced under the chair", any("turns to @chalmers" in t for t in chair))
    check("a non-voice line passes through under the chair", any("a meta line" in t for t in chair))


@with_tmp_threads
def test_post_turn_flags_a_silent_voice_not_as_the_voice():
    s = sym.Symposium(["sangha"], "#symposium")
    s._post_turn("sangha", "(silence)")
    posts = drain(s)
    check("a silent voice posts a chair diagnostic, not '(silence)' under the voice",
          any(w == sym.ROUTER_NICK and "is quiet" in t for w, t in posts))
    check("nothing was posted under the voice nick", not any(w == "sangha" for w, _ in posts))


@with_tmp_threads
def test_conversation_prompt_has_no_power_framing():
    s = sym.Symposium(["sangha", "chalmers"], "#symposium")
    s.transcript = ["steve: what is the good life?"]
    s._round_seen = {"sangha": 0, "chalmers": 0}
    p = s._turn_prompt("sangha", ["sangha", "chalmers"], s.transcript)
    low = p.lower()
    check("the prompt names the other voice + Steve", "chalmers" in p and "Steve" in p)
    check("it carries the conversation framing + {OVER}", "symposium" in low and "{over}" in low)
    check("it confers NO power (no sudo / run-anything / full-power)",
          "sudo" not in low and "run anything" not in low and "full power" not in low)
    check("it serves the human's line to the voice", "what is the good life" in p)


def main():
    for fn in (test_thread_name_and_irc_safe, test_floor_gate_is_token_cost_not_power,
               test_human_line_opens_a_round_voices_respond_under_their_nicks,
               test_addressing_one_voice_with_at_mention,
               test_post_turn_strips_terminator_and_routes_chair_lines,
               test_post_turn_flags_a_silent_voice_not_as_the_voice,
               test_conversation_prompt_has_no_power_framing):
        fn()
    print()
    if _FAILS:
        print("FAILED: %d" % len(_FAILS))
        for f in _FAILS:
            print("  - " + f)
        sys.exit(1)
    print("all symposium unit tests passed")


if __name__ == "__main__":
    main()
