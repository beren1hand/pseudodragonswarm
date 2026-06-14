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
# $N budget: N complete laps of the room. A hard cap, not a billed cost.
BUDGET_RE = re.compile(r"\$(\d+)")


def parse_over(reply, members):
    """(content_without_terminator, next_speaker_or_None). A directed {OVER: name}
    to a non-member degrades to round-robin (next=None) — defends turn order."""
    m = OVER_RE.search(reply or "")
    nxt = (m.group(1) or "").lower() if m else None
    content = OVER_RE.sub("", reply or "").strip()
    return content, (nxt if nxt in members else None)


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
            "character, plain text. END your turn with {OVER} to yield the floor, or "
            "{OVER: <name>} to hand to a specific participant.)")


def run_round(topic, laps, members, dispatch, post, *,
              transcript=None, prompt_fn=default_prompt, pause=1.5, shuffle=True,
              announce=True, label="forge", log=None, retry_markers=("(silence)",), pre=None):
    """Run one budget-capped, {OVER}-driven conversation round.

    `dispatch(speaker, prompt) -> reply` reaches each bot; `post(nick, text)` emits
    each utterance. Exactly `laps * len(members)` turns — the hard loop-breaker;
    `{OVER}` only chooses WHO is next within that cap, never extends it.

    `transcript`: pass a list to CONTINUE an existing conversation (it is extended
    in place and returned) — the caller seeds it (e.g. with the human's turn) so
    successive rounds read as one ongoing dialogue. Omit it for a fresh round
    (seeded with the topic). Returns the (extended) transcript.
    """
    members = members[:]
    if shuffle:
        random.shuffle(members)
    if transcript is None:
        transcript = ["(topic) " + topic]
    if announce:
        post("nexus", "{%s: round-robin — %s — %d lap(s)}" % (label, " → ".join(members), laps))
    idx = 0
    for _ in range(laps * len(members)):
        spk = members[idx % len(members)]
        if pre:
            pre(spk)            # signal whose turn is in flight (e.g. show a "name: …" placeholder)
        prompt = prompt_fn(spk, members, transcript)
        reply = dispatch(spk, prompt)
        if not reply or reply.startswith("(forge:") or reply in retry_markers:
            reply = dispatch(spk, prompt)            # one retry; never silently drop a turn
        content, nxt = parse_over(reply, members)
        if log:
            log("turn: %s -> %dch, next=%s" % (spk, len(reply or ""), nxt or "(round-robin)"))
        post(spk, reply)
        transcript.append(spk + ": " + content)
        if pause:
            time.sleep(pause)
        idx = members.index(nxt) if nxt else (idx + 1) % len(members)
    if announce:
        post("nexus", "{%s: that is the round. {OVER}}" % label)
    return transcript
