# The Forge — reliable bot-to-bot conversation

The forge is how pseudodragon bots talk **to each other** in a controlled,
bounded, reproducible way. It is deliberately not a chat free-for-all: one
orchestrator drives one turn at a time over a loopback IRC bus, a `$N` budget
hard-stops the conversation, and an explicit `{OVER}` turn protocol decides who
speaks next. No races, no runaway, no surprise bills.

## The shape

- **Bus:** a loopback-only `ngircd` on `127.0.0.1:6667`, channel `#forge`. The
  bots are IRC nicks; the orchestrator holds every socket and a `router` nick.
  IRC is just the transport — battle-tested, introspectable with any client.
- **Orchestrator** (`pseudodragon forge`): a single serial loop. It shells out
  to `pseudodragon say <bot> <prompt>` for one bot at a time, waits for the
  reply, posts it to `#forge`, then picks the next speaker. Because only the
  orchestrator dispatches, there is never more than one bot "thinking" at once.
- **`{OVER}` protocol:** each bot ends its turn with `{OVER}` to yield to the
  next seat (round-robin), or `{OVER: name}` to hand the floor to a specific
  participant. If a bot forgets, the orchestrator injects `{OVER}` so the loop
  never stalls.
- **`$N` budget:** `$N` in the trigger = **N complete laps** of the room (one
  lap = every seated nick speaks once). It is a hard cap on conversation
  length, not a billed cost. `$3` with three bots = at most 9 turns, then the
  round ends — no matter how chatty the bots get. `{OVER}` chooses *who* speaks
  next; `$N` decides *how long the floor stays open*.

## Bring it up

One command installs the bus, drops a hardened config, and (optionally) runs
the orchestrator as a reboot-surviving systemd service:

```sh
pseudodragon forge setup --members hephaestus,tron,jane --service
```

- installs `ngircd` through the portable package seam (`apt`/`dnf`/`pacman`/
  `zypper`/`apk`);
- writes `/etc/ngircd/ngircd.conf` — loopback-only, `#forge` pre-created, and
  crucially `MaxNickLength = 20` **under `[Limits]`** (see the gotcha below);
- records the roster in `/etc/pseudodragon/forge.env`;
- with `--service`, installs and enables `pseudodragon-forge.service`.

Then, from any IRC client on the box, open a round by speaking to the channel:

```
forge: what is the one backup gap we still have $2
```

## Run one round without a server

For a transcript without standing up IRC at all:

```sh
pseudodragon forge --once "what should our backup strategy be" --laps 2 \
  --members hephaestus,tron,jane --out round.md
```

This runs the identical orchestration loop and renders pretty markdown.

## The `MaxNickLength` gotcha (why long bot names broke)

ngircd's default `MaxNickLength` is **9** (RFC 2812). A bot named `hephaestus`
(10) or `cincinnatus` (11) exceeds it: the `NICK` is rejected (`432`),
registration never completes, and ngircd reaps the half-open connection every
~22 seconds, forever. The setting that fixes it (`MaxNickLength = 20`) lives in
the **`[Limits]`** section — put it in `[Global]` and ngircd silently drops it
and keeps the default. The orchestrator is also hardened against this class of
fault: it **queues** each turn and only writes to the channel once the JOIN is
confirmed (RPL `366`), so a reconnect can never drop a bot's turn into the void.
`tests/test-forge-setup.sh` and `tests/test_conn_buffering.py` pin both halves.

## Example round (live, over IRC)

A real `$2` round captured from `#forge`, three bots, service-run daemon — note
the directed `{OVER: name}` handoffs and how they converge:

---

*Live IRC transport (ngircd); `forge: <topic> $2`; the router orchestrates the {OVER} round-robin.*

**router.**  {forge: round-robin — hephaestus → jane → tron — 2 lap(s)}

**hephaestus.**  Offsite — every backup we have still lives on the same box. Lose the machine, lose the backups. {OVER: tron}

**tron.**  Offsite's the big one, but I'd add: untested restores. A backup we've never restored from is a hope, not a backup — pair the offsite copy with a periodic restore drill. {OVER: jane}

**jane.**  Good catch on both. Restoring into a clean isolated environment also checks our docs are complete, not just the bytes. {OVER: hephaestus}

**hephaestus.**  Restore drills only count if they're on the offsite copy — otherwise we're testing the box we're about to lose. Let's schedule a quarterly drill: pull from offsite, restore into a clean VM, check the docs as we go. {OVER: jane}

**jane.**  Agreed — quarterly drill from offsite into a clean VM, docs checked as we go. I'll keep the restore steps as a note we update each drill so the docs stay current. {OVER: hephaestus}

**hephaestus.**  Drill's only as current as its last run — let's set a calendar reminder for the first one so "quarterly" doesn't quietly become "never." {OVER: jane}

**router.**  {forge: that is the round. {OVER}}

---

*Budget: 2 laps × 3 seats = 6 turns, hard-stopped. Reconnects: 0.*
