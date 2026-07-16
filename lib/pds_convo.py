#% tool: pds_convo.py
#% what: shared serial conversation engine for the nexus — one-turn loop, $N budget cap, {OVER} routing
#% kind: library
#% owner: hephaestus
#% test: tests/test_convo.py tests/test_over_and_budget.py tests/test_notation.py
#% stage: blessed
"""pds_convo — the shared conversation engine for the nexus family.

The reliability story for any room with >1 bot, in one place so every front-end
shares it (forge IRC, the artificer round-table, council): a single SERIAL loop,
one turn at a time; an `$N`-lap budget that is a HARD cap (no handoff sequence can
exceed laps*len(members)); the `{OVER}` terminator picks the next speaker
(round-robin, or `{OVER: name}` directed). No concurrency between bots → no races,
no runaway.

It is deliberately agnostic to:
  - TRANSPORT  — `post(nick, text)` emits an utterance (IRC PRIVMSG, a terminal
                 print, a markdown buffer — caller's choice).
  - DISPATCH   — `dispatch(speaker, prompt) -> reply` reaches a bot (a `pds say`
                 one-shot for episodic bots, or `pds-session-ask` inject+capture
                 for continuous bots — caller's choice).

So the budget/turn-taking logic cross-pollinates: improve it here, every front-end
benefits. stdlib only.
"""
import random
import re
import time

# {OVER} terminator: bare = yield (round-robin); {OVER: name} = directed handoff.
# Anchored at end-of-text so a mid-sentence {OVER} is not a terminator.
OVER_RE = re.compile(r"\{OVER(?::\s*([a-z0-9_]+))?\}\s*$", re.I)
# {OVER_AND_OUT} terminator: "I've said all I have" — drop the speaker from the
# rotation (not called again until someone tags them). Optional directed handoff too.
# Checked BEFORE OVER_RE (OVER_RE won't match the longer token anyway).
OUT_RE = re.compile(r"\{OVER[ _]AND[ _]OUT(?::\s*([a-z0-9_]+))?\}\s*$", re.I)
# $N budget: N complete laps of the room. A hard cap, not a billed cost.
BUDGET_RE = re.compile(r"\$(\d+)")


def parse_over(reply, members):
    """(content_without_terminator, next_speaker_or_None). A directed {OVER: name}
    to a non-member degrades to round-robin (next=None) — defends turn order."""
    m = OVER_RE.search(reply or "")
    nxt = (m.group(1) or "").lower() if m else None
    content = OVER_RE.sub("", reply or "").strip()
    return content, (nxt if nxt in members else None)


def parse_turn(reply, members):
    """(content, next_speaker_or_None, done). `done` is True when the speaker signed
    off with {OVER_AND_OUT} — drop them from the rotation. `next_speaker` comes from an
    optional directed handoff ({OVER: name} or {OVER_AND_OUT: name}), validated against
    `members` (so a tag re-adds a bot that had bowed out). Extends parse_over."""
    m = OUT_RE.search(reply or "")
    if m:
        nxt = (m.group(1) or "").lower()
        content = OUT_RE.sub("", reply or "").strip()
        return content, (nxt if nxt in members else None), True
    content, nxt = parse_over(reply, members)
    return content, nxt, False


def parse_budget(text, default=1):
    """(laps, topic_without_budget). `$N` => N laps; absent => `default`."""
    m = BUDGET_RE.search(text or "")
    laps = int(m.group(1)) if m else default
    topic = BUDGET_RE.sub("", text or "").strip()
    return laps, topic


def default_prompt(speaker, members, transcript):
    """The round-robin framing used by the forge. Front-ends can pass their own."""
    ctx = "\n".join(transcript)
    return (ctx + "\n\n(You are " + speaker + ", in a round-robin forge conversation among "
            + ", ".join(members) + ". Reply to the discussion in 1-2 short sentences, in "
            "character, plain text. END your turn with {OVER} to yield the floor, "
            "{OVER: <name>} to hand to a specific participant, or {OVER_AND_OUT} when you've "
            "said all you have — you leave the rotation until someone tags you.)")


def run_round(topic, laps, members, dispatch, post, *,
              transcript=None, prompt_fn=default_prompt, pause=1.5, shuffle=True,
              announce=True, label="forge", log=None, retry_markers=("(silence)",), pre=None):
    """Run one budget-capped, {OVER}-driven conversation round.

    `dispatch(speaker, prompt) -> reply` reaches each bot; `post(nick, text)` emits
    each utterance. UP TO `laps * len(members)` turns — the hard loop-breaker; `{OVER}`
    only chooses WHO is next within that cap, never extends it. The round ends EARLY
    when every bot has bowed out with {OVER_AND_OUT} (round-robin stops, remaining
    budget is dropped). A bot that bows out leaves the rotation until a tag
    ({OVER: name}, or the caller seeding it next round) re-adds it.

    `transcript`: pass a list to CONTINUE an existing conversation (it is extended
    in place and returned) — the caller seeds it (e.g. with the human's turn) so
    successive rounds read as one ongoing dialogue. Omit it for a fresh round
    (seeded with the topic). Returns the (extended) transcript.
    """
    roster = members[:]
    if shuffle:
        random.shuffle(roster)
    if transcript is None:
        transcript = ["(topic) " + topic]
    if announce:
        post("nexus", "{%s: round-robin — %s — up to %d lap(s)}" % (label, " → ".join(roster), laps))
    active = roster[:]                       # current rotation; {OVER_AND_OUT} drops a bot from it
    spk = active[0]
    for _ in range(laps * len(roster)):      # hard cap; ends sooner if everyone bows out
        if not active:
            break
        if spk not in active:                # safety: fall back to round-robin
            spk = active[0]
        if pre:
            pre(spk)            # signal whose turn is in flight (e.g. show a "name: …" placeholder)
        prompt = prompt_fn(spk, roster, transcript)   # prompt always sees the FULL roster
        reply = dispatch(spk, prompt)
        if not reply or reply.startswith("(forge:") or reply in retry_markers:
            reply = dispatch(spk, prompt)            # one retry; never silently drop a turn
        content, nxt, done = parse_turn(reply, roster)
        if log:
            log("turn: %s -> %dch next=%s%s" % (spk, len(reply or ""), nxt or "(rr)", " OUT" if done else ""))
        post(spk, reply)
        transcript.append(spk + ": " + content)
        if pause:
            time.sleep(pause)
        prev_i = active.index(spk)
        if done:
            active.remove(spk)               # bow out of the rotation
        if not active:
            break                            # all bowed out -> stop; budget resets (floor to caller)
        if nxt:
            if nxt not in active:
                active.append(nxt)           # a tag re-adds a bowed-out bot
            spk = nxt
        elif done:
            spk = active[prev_i % len(active)]       # the bot that followed spk (now at prev_i)
        else:
            spk = active[(prev_i + 1) % len(active)]  # normal round-robin
    if announce:
        post("nexus", "{%s: that is the round. {OVER}}" % label)
    return transcript
