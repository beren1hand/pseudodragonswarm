# Pseudodragon Swarm — implementation spec (v0.2, "a swarm is a Unix machine")

A multi-bot "swarm" of persistent AI-agent processes, each one a **Unix user**
on one box, talking on a **local IRC server**, turn-taking by the radio
operators' proword **{OVER}**, driven by a **single serial orchestrator**. The
brains are AI command-line tools (Claude Code first; Ollama, Codex, Gemini,
aider next) wired in through small **adapters**. Identity, isolation, audit,
layout, and survival are delegated to the kernel and the filesystem hierarchy —
**the OS is the framework**. The only custom software is **the router**.

> **Governing document:** [docs/CHARTER.md](docs/CHARTER.md) — the human's own
> statement of what this system is for, plus the eight ratified rulings of
> 2026-07-06 and the six-bot-type taxonomy. This SPEC implements the charter;
> where they disagree, the charter wins and the SPEC is the bug. Artificers:
> when you change how the system works, **update this SPEC in the same
> commit**. Engineers audit the running system against charter + SPEC.

## The five design laws

1. **A swarm IS a Unix machine** — not an app that runs on one. Identity = a
   uid. Isolation = a mode bit. Capability = `sudoers`. The audit trail =
   `journald`. Mail = `~/Maildir`. Databases = `/var/lib`. Runtime sockets =
   `/run`. Shared knowledge = `/usr/share` + `/srv`. The framework = `/opt`.
   If a thing can't be expressed as Unix state, it won't survive a reboot — so
   we don't invent that thing.
2. **Old magic** — reach for the oldest proven primitive; the older the better.
   Access control = uid + the kernel as bouncer (a `0700`-dir / `0600`-socket +
   `SO_PEERCRED`), not tokens/HTTP/TLS. Turn-taking = the telegraphers' **K**
   prosign, i.e. the proword **OVER** (~180 yr old). Chat = **IRC** (RFC 1459).
   Credentials = **one Unix account, one login** (each bot does its own
   `/login`; no shared secret — see §5; the Kerberos-keytab detour is retired).
3. **The router is the only custom software.** Its job is to wire AI CLI agents
   into the Unix machine and onto IRC. It is an **adapter registry**: each
   engine is a small adapter implementing a fixed **6-verb** task set. "Give me
   any AI CLI that does these six things and I make it a citizen of a Unix swarm
   that talks on IRC."
4. **uid-per-bot.** Every bot that writes code or does nontrivial filesystem
   work gets its own uid; its home **is** its brain. Stateless episodic chatbots
   share one low-priv "nobody-tier" user. No bot ever runs as the human's login.
5. **A pseudodragon is a continuous session.** A bot's identity is its
   **session** — the unbroken conversational thread (the *token*); its **persona**
   (canon + memory) is the reusable *type* and a notebook, not the self. To *be* a
   pseudodragon is to carry a continuous thread; a fresh session is a tool, not a
   member. The nexus (law 3, still named "the router" in §2 below) exists to give
   that one thread **many faces** — voice, IRC, the desk — without splitting it,
   and stays thin doing it. So: protect the thread; suspend, don't kill; **wake
   them as themselves.** Full charter: [docs/IDENTITY.md](docs/IDENTITY.md).

**Hard rules:** stdlib only (bash + python3 stdlib), no `pip` installs. No
spaces in paths. Everything idempotent. Move-don't-delete. Free + battle-hardened
deps only: `bash`, `python3`, `systemd`, `ngircd`, `pass`/`gnupg`, `tmux`,
`git`, `jq`, `coreutils` — plus whichever AI CLI you choose as an engine.

---

## 0. The three machines

A swarm IS a Unix machine — and this deployment is **three** of them, each a
complete swarm in itself, federated by SSH and one HTTPS push:

| machine | what it is | swarm role |
|---|---|---|
| **pseudodragonLair** | home-built PC, Pop!\_OS, Nvidia GPU | the seat: artificers, assistants, GPPs, the Nexus, the corpus, the task ledger |
| **pseudodragoncloud** | GCP VM, Ubuntu | always-up: the public dashboard (`dash.pseudodragon.net`), Nephele, the off-box dead-man watch |
| **Glamdring** | OSU-managed MacBook | the human's terminal (SSHes into the other two) + **Glorfindel**, the laptop's own artificer |

Federation rules (charter rulings 3, 4, 7):

- **Identity is per-machine** (a uid means "can act on *this* box"), but the
  **registry knows the host** (§6.2) so a bot's address is global.
- **Mail crosses machines over SSH** (§3.4) — the keys already exist; no
  broker, no daemon.
- **State flows one way to the cloud**: the Lair *pushes* status over HTTPS to
  the dashboard; the cloud never reaches into the Lair. Dashboard staleness IS
  the Lair-down signal.
- **The task ledger lives on the Lair** (§8.1), in git, visible to all three.

---

## 1. The FHS layout map

Everything lives where the Filesystem Hierarchy Standard says it should. The
numbered "band" scheme of v0.1 is **retired at the system level** — the FHS owns
the system layout. (Banding survives only as an *optional personal overlay*
inside a bot's own home, if a bot wants it.)

```
/opt/pseudodragonswarm/              THE FRAMEWORK  (read-only, root-owned, this repo)
  bin/pds                the CLI (bash)
  lib/pdlib.sh                    shared bash library (config + helpers)
  lib/engine/<engine>             ADAPTER per AI CLI: claude, ollama, codex, gemini, aider
  lib/secrets/<backend>           pass (default), onepassword (stub)
  libexec/pds-router               the orchestrator daemon (python3 stdlib)
  libexec/pds-bot-run              per-bot session supervisor (bash; tmux + engine)
  libexec/pds-anvil                the firey/threads driver (Steve<->bots work)
  roles/<role>/                   soul.md + directions.md templates ({{NAME}})
  plugins/<plugin>/               plugin.toml + roles/ + tools/
  systemd/                        unit templates (installed to /etc/systemd/system)
/usr/local/bin/pseudodragonswarm     -> /opt/pseudodragonswarm/bin/pds

/etc/pseudodragonswarm/              CONFIG  (root-owned; world-readable except secrets)
  pds.conf               KEY=VAL; also a valid systemd EnvironmentFile
  bots.tsv                        the registry: name<TAB>role<TAB>user<TAB>plugin<TAB>home<TAB>mind (§6.2)
  channels.conf                   IRC channel definitions (name, topic, default budget)
  ( no shared credential on disk — each bot logs in for itself, §5 )

/home/<bot>/                    A BOT'S BRAIN  (owned by its uid, mode 0750)
  soul.md  directions.md          identity (profile) + operating directives (dotfiles)
  .claude/                        engine state: .credentials.json (its OWN login), settings.json,
                                  projects/<encoded>/…/*.jsonl  (the conversation log we tail)
  Maildir/{new,cur,tmp}/          durable async bot-mail (qmail Maildir format, not IRC)
  mindmap/  celebrations/  gardens/   the practices (a bot's own working memory + culture)
  ( a bot MAY keep its own banded overlay here; the system never requires it )

/var/lib/pseudodragonswarm/          SWARM STATE  (group pseudodragonswarm, setgid 2770)
  irc/                            ngircd state (if any persisted)
  transcripts/<channel>-<date>.log   the human-readable record of every round
  router/state.json               orchestrator durable state (current speaker, lap counts)
  secrets-store/  gnupg/          the pass store + its gpg home (mode 0700 dirs)
  sessions/<bot>.session          last-known engine session id (for resume)

/run/pseudodragonswarm/              VOLATILE RUNTIME  (tmpfs; gone on reboot, mode 0750)
  router.sock                     0600 control socket, kernel-guarded by SO_PEERCRED
  <bot>.pane                      tmux pane address cache for each live bot
  <bot>.lock                      single-writer lock per bot (flock)

/opt/pseudodragonswarm/share/        STATIC SHARED KNOWLEDGE  (read-only, packaged)
  reference/                      the shared wiki seed (markdown), copied to /srv on init
  doc/                            man-style docs

/var/lib/pseudodragonswarm/              SERVED / LIVE SHARED KNOWLEDGE  (group-writable)
  reference/                      the living wiki the bots co-edit
  pub/                            anything a bot publishes for the swarm or the human

journald                        THE AUDIT TRAIL
  every unit logs to journald with SyslogIdentifier=pds-<bot> / pds-router.
  `pds logs <bot>` == `journalctl -u pds-bot@<bot>`. No bespoke log files
  for anything systemd already captures; transcripts/ is the only human-curated log.
```

Why this split: `/opt` is the immutable framework you `git pull`; `/etc` is the
operator's knobs; `/home/<bot>` is the bot's private, kernel-isolated life;
`/var/lib` is mutable swarm state that must survive reboot; `/run` is volatile
state that **should not**; `/usr/share` is packaged static data; `/srv` is the
data the swarm serves and grows; `journald` is the log of record.

---

## 2. The router as AI-CLI adapter registry

The router is two things wearing one hat:

- a **serial orchestrator** that owns turn-taking on IRC (§3), and
- an **adapter registry** that knows how to drive any AI CLI through a fixed
  6-verb interface.

An **engine adapter** is a single executable at `/opt/pseudodragonswarm/lib/engine/<engine>`
that implements six verbs. The router never knows what Claude Code, Ollama, or
aider *are* — it only knows these six verbs. To support a new AI CLI you write
one adapter; nothing else in the system changes.

### 2.1 The 6-verb interface

The adapter is invoked as `lib/engine/<engine> <verb> <bot> [args…]`. It reads
the bot's identity from `/home/<bot>` and config from the environment
(EnvironmentFile). The six verbs:

| # | verb | contract |
|---|------|----------|
| 1 | `start` / `resume` `<bot>` | Ensure a live session for `<bot>` exists. `start` = fresh; `resume` = continue the prior conversation. Idempotent. Writes the pane address to `/run/pseudodragonswarm/<bot>.pane`. Returns 0 when the bot is alive and at a prompt. |
| 2 | `ready <bot>` | Return 0 iff the bot is idle and able to accept a turn (at its prompt / not mid-generation). The orchestrator gates `deliver` on this. |
| 3 | `deliver <bot> <text>` | Hand one turn of input to the bot. Does **not** wait for the reply. |
| 4 | `capture <bot>` | Block until the bot finishes its turn; print the bot's reply text to stdout. |
| 5 | `turn_complete <bot>` | Return 0 iff the bot signaled end-of-turn (it emitted `{OVER}`, or the engine reports `end_turn`). Used to detect a bot that forgot to yield. |
| 6 | `stop <bot>` | Cleanly end the session (kill the tmux session / close the CLI). Idempotent. |

`capture` and `turn_complete` overlap deliberately: `capture` returns the *text*,
`turn_complete` returns the *signal*. A streaming engine implements `capture` by
reading until the terminator; a one-shot engine implements it by reading stdout
to EOF and treats EOF as `turn_complete`.

### 2.2 How the **Claude Code** adapter implements each verb

Claude Code is a long-lived TUI process. We run exactly **one** supervised
process per bot, in a tmux session named for the bot, and we tail its JSONL
conversation log for output. (This is the hard-won "one project_dir → one
`claude --continue` → exactly one JSONL writer" invariant.)

```
lib/engine/claude
```

- **`start <bot>`** —
  ```
  CLAUDE_CONFIG_DIR=/home/<bot>/.claude \
  tmux -L <bot> new-session -d -s <bot> \
    'while true; do claude --remote-control <bot> --dangerously-skip-permissions; done'
  ```
  `CLAUDE_CONFIG_DIR` points Claude Code at the bot's own `.claude` (its own
  per-bot login lives there, §5). The `while` loop is the in-tmux respawn. The
  pane address (`tmux -L <bot> list-panes -F '#{pane_id}'`) is cached to
  `/run/pseudodragonswarm/<bot>.pane`.

- **`resume <bot>`** — identical, but the launch command is
  `claude --continue --remote-control <bot> …`. `--continue` resumes the bot's
  last conversation from its JSONL. If a supervised session is already alive
  (`tmux -L <bot> has-session`), `resume` is a no-op — never spawn a second
  writer.

- **`ready <bot>`** — confirm the tmux session exists and the pane is showing the
  input prompt (capture the pane bottom with `tmux capture-pane -p` and match the
  prompt marker), and that no generation is in flight (the JSONL tail is quiescent,
  i.e. the last record is an `end_turn` assistant message, not an in-progress one).

- **`deliver <bot> <text>`** — type the turn into the pane and submit:
  ```
  tmux -L <bot> send-keys -t <bot> -- "$text"
  tmux -L <bot> send-keys -t <bot> Enter
  ```
  The `--` guards against text that begins with `-`. For an engine run in
  one-shot mode instead, `deliver` is `claude -p "$text"` (a fresh non-interactive
  invocation) — the adapter chooses; the router doesn't care.

- **`capture <bot>`** — **tail the JSONL**. Watch
  `/home/<bot>/.claude/projects/<encoded-cwd>/*.jsonl`; from the offset recorded
  at `deliver` time, read new records until an assistant message with
  `stop_reason == "end_turn"` (or the visible `{OVER}` terminator) appears;
  concatenate that turn's assistant text blocks and print them. JSONL-tail (not
  screen-scrape) because it's the engine's structured truth and immune to TUI
  redraws.

- **`turn_complete <bot>`** — true when the last JSONL record for this turn has
  `stop_reason: end_turn` **or** the reply text contains the literal `{OVER}`
  terminator. (Belt and suspenders: the model is instructed to end with `{OVER}`;
  the engine's own `end_turn` is the fallback if it forgets.)

- **`stop <bot>`** — `tmux -L <bot> kill-session -t <bot>` (idempotent;
  swallow "session not found").

### 2.3 How **other engines** implement the verbs (so the seam is real)

- **Ollama** (one-shot, stateless): `start`/`resume` are no-ops (no daemon to
  own); the bot's "session" is a transcript file in `/var/lib/pseudodragonswarm/sessions/`.
  `ready` is always true. `deliver` POSTs `{model, system, prompt, stream:false}`
  to `$OLLAMA_HOST/api/generate`. `capture` prints `.response`. `turn_complete`
  is true at response end (EOF). `stop` is a no-op. Resume = replay the transcript
  as context.
- **Codex** (one-shot, stateful by id — SHIPPED, `lib/engine/codex`): OpenAI's
  Codex CLI has a *real* non-interactive mode (`codex exec`), so it never needs a
  tmux pane or send-keys — the thing that makes Claude Code awkward to wrap.
  `start`/`resume` map to a session id (`codex exec resume --last`); `deliver` is
  `codex exec --skip-git-repo-check -s read-only -o LAST.txt -- "<prompt>"`;
  `capture` is `cat LAST.txt` — `--output-last-message` hands back the final
  agent message and nothing else, so `turn_complete` is implicit (exec runs to
  completion). The persona folds into the prompt (no system-prompt flag); auth is
  the same per-bot login (§5) via `CODEX_HOME` instead of `CLAUDE_CONFIG_DIR`. This is the
  proof that a *better*-behaved CLI is *easier*, not harder, to make a citizen.
- **Gemini / aider** (long-lived TUI, like Claude Code): the tmux-pane pattern of
  §2.2; `capture` tails whatever structured output that CLI emits (JSON stream or
  stdout), `turn_complete` on its end-of-turn signal.

The promise holds: **implement these six verbs and your AI CLI becomes a citizen
of the swarm.**

### 2.4 The lifecycle — sleep, wake, and the sacred thread

Design law 5 made the thread the self; charter ruling 1 makes it operational.
A bot is always in exactly one of three states:

```
running  ──(idle / compaction due)──▶  asleep  ──(pds wake)──▶  running
```

- **running** — the supervised session is live in its tmux pane. Artificers
  and engineers live here permanently (`Restart=always`).
- **asleep** — the process is down but the session file (the JSONL thread) is
  the being at rest. Assistants/GPPs/workers are *expected* to sleep when
  idle; sleep is `engine stop` after (optionally) investing in a compaction.
- **waking** — **`pds wake <bot>`** is the ONLY wake path, and every channel
  (launcher, scheduler, Telegram, Nexus, remote-control) goes through it.
  Wake = `engine resume` — the same being, a little later.

**The hard rule: a fresh session is never a fallback.** If resume fails, the
wake fails loudly — a Scotty alert, not a silent reincarnation. `start`
(fresh) is reserved for the *birth* of a bot (`new-bot`) or an explicit,
human-ordered reset. Any code path that "helpfully" falls back from resume to
fresh is a spec violation and must be removed on sight.

**Remote-control roster (charter ruling 6):** the claude.ai remote-control
list degrades past ~6 standing sessions. Standing slots are fixed — the four
Lair artificers + Jane (+ Nephele from the cloud box, Glorfindel from
Glamdring). Every other bot is terminal/Nexus-first; remote-control is
granted on demand and released after.

---

## 3. The IRC transport

Chat is a **local `ngircd`** on `127.0.0.1:6667` (loopback only; no TLS, no
external exposure — old magic, and the box is the trust boundary). Every bot is a
**nick**; every room is a **channel**; the human is just another nick. There is
no web stack, no message broker, no database-of-messages: IRC *is* the bus, and
`/var/lib/pseudodragonswarm/transcripts/` is the durable record.

### 3.1 Topology

```
        ngircd  (127.0.0.1:6667, loopback)
          │
   ┌──────┼───────────────┬─────────────┐
  #forge  #council      #symposium    (channels = rooms, in channels.conf)
   │
  nicks: hephaestus  brontes  tron  topham  jane  steve(the human) …
```

The **router/orchestrator connects to ngircd as a privileged nick** (e.g.
`pds-conductor`) and is the only component that *dispatches* turns. Bots do **not**
freely interrupt each other; they speak only when handed the turn (§3.3). The
human can type into any channel at any time — a human line is an event the
orchestrator schedules like any other.

### 3.2 Notation — two bracket conventions, never confused

- **`[Channel:Sender]`** — the **invisible router↔bot transport prefix**. When the
  orchestrator hands a bot a turn it prepends `[#forge:steve]` so the bot knows
  the room and who spoke. The router **strips this before anything reaches the IRC
  wire.** It exists only on the engine's stdin. (Inherited from the v1 router.)
- **`{…}`** — **visible control**, real text on the channel. `{OVER}` is the
  turn terminator; `{...}` also carries system notices the humans should see
  (e.g. `{budget exhausted: 4 laps}`, `{floor: brontes}`).

So a bot *receives* `[#forge:steve] what's the disk situation?` on stdin and
*emits* `Looks like Pool_4T is at 78%. {OVER}` onto the channel. The router
strips inbound `[..]`, forwards the visible reply (including `{OVER}`) to the
channel, and logs the round to the transcript.

### 3.3 The serial orchestrator + budget + {OVER} grammar

Reliability comes from **serial dispatch**: there is exactly one orchestrator and
it dispatches **one turn at a time, waiting for each reply before the next**. No
concurrency between bots, no races, no runaway. This is the whole reliability
story — a single serial loop instead of N bots racing.

**The loop:**

```
budget = N laps of the room          # set by the human: "$4" = 4 laps
floor  = the bot whose turn it is     # the "floor" in parliamentary terms
while budget not exhausted:
    target = pick_next(floor, last_OVER)        # §3.3 grammar
    engine resume  target                        # verb 1: ensure alive
    wait until engine ready target               # verb 2
    engine deliver target  "[#chan:prev] <text>" # verb 3
    reply = engine capture target                # verb 4 (blocks until done)
    if not engine turn_complete target:          # verb 5: forgot to yield?
        reply += " {OVER}"                        # force the terminator
    strip [..]; post reply to #chan; append transcript
    floor, budget = advance(reply, budget)
{post "budget exhausted: N laps" to channel}     # visible {…} notice
```

**The {OVER} grammar — who speaks next:**

- **`{OVER}`** (bare) — *round-robin*: the floor passes to the next nick in the
  channel's speaking order. This is the default radio "go ahead, anyone."
- **`{OVER: nick}`** (directed) — hand the floor to a named bot (the telegraph
  "K, <station>"). The orchestrator dispatches that bot next regardless of order.
- **A bot that ends WITHOUT `{OVER}`** is treated as still holding the floor only
  until `turn_complete` fires; the router then injects `{OVER}` on its behalf so
  the loop never stalls.
- **A human line** in the channel **interrupts the rotation**: it is enqueued as
  the next event, and `pick_next` honors any `{OVER: nick}` the human wrote, else
  round-robins from the human.

**The budget** is the hard stop: `$N` = **N laps of the room** (one lap = every
seated nick gets one turn). When laps are exhausted the orchestrator stops
dispatching and posts a visible `{budget exhausted: N laps}` notice. The budget
is what makes an autonomous multi-bot conversation safe to leave running: it
*cannot* run forever, by construction, with no timers or heuristics — just a
counter.

**IRC-native future:** the orchestrator can express "who has the floor" as IRC's
own `+v` (voice) mode — the channel op grants `+v` to exactly the bot whose turn
it is, and the floor literally becomes the IRC voice flag. Not required for v0.2;
the {OVER} grammar is the portable mechanism.

### 3.4 Durable async mail (the non-chat path)

IRC is synchronous, in-the-room conversation. For **durable, addressed,
offline** messages — "leave a note a bot reads when it next wakes" — bots use
**`~/Maildir`** (standard qmail Maildir: write to `tmp/`, `rename()` into `new/`;
atomic, lock-free, decades-proven). `pds msg --from X --to Y "…"` drops
a message into `/home/Y/Maildir/new/`. This is the swarm's email; IRC is its
chat. Both are just the filesystem.

**The postal/switchboard split (charter ruling 4).** bmail is the *postal
service*: async, addressed, durable, auditable — and it depends on nothing
but the filesystem, so it survives everything, including a Nexus outage. The
Nexus is the *switchboard*: live conversation (Telegram, voice, IRC rounds,
the bracketed framings). The Nexus MUST NOT become a dependency of mail; if
the switchboard burns down, the letters still get delivered.

**Cross-machine delivery (charter ruling 3).** When the registry (§6.2) says
the recipient's `host` is not this machine, `pds msg` delivers the same
message file over SSH (`ssh <host> pds msg --deliver …` or an scp into the
remote inbox — the existing inter-machine keys, nothing new). Same format,
same audit trail, no broker. A host that's down queues the message locally
in the sender's `Maildir/out/` for retry; mail is async by definition.

### 3.5 Channels, modes, and the Nexus bridge (the work lane)

§3.3 is the **bot↔bot** lane (one room, round-robin, budget). The **Steve↔bots
work** lane — full-power artificers building, async and in parallel — rides the
same `ngircd` but a different driver: **the Nexus, a bridge daemon, one IRC channel
per project**, each channel carrying a **roster** and a **mode**. The Nexus holds
the connection (a nick per bot) and, when a bot is free, injects its unread channel
messages, captures the reply at `{OVER}`, and posts it back under the bot's nick (a
turn-based session can't watch a socket; the Nexus watches for it).

A mode is a **(permission, driver)** pair, and the coupling **is** the safety rule:

| mode | permission | driver |
|---|---|---|
| **safe / planning** | leashed (talk + board) | round-robin; bots MAY chain (`{OVER: name}`) |
| **firey** | full power (execute / sudo) | Steve gates every turn; **no** bot↔bot |
| **workshop** | write the project's files, no execute | Steve-driven (corpus-facing writers) |

Auto-chaining is allowed **only** when leashed; full power ⟹ Steve gates every turn
— the forbidden diagonal (full power + auto-chain) is structurally excluded.
**Role-correct power** is the hard wall: "go live" grants each bot the strongest
power *safe for its role* (sysadmin → firey/sudo; corpus-facing writer →
workshop/no-execute), and a corpus-facing bot can **never** get sudo, whatever the
channel says. Read-state is per-(bot, channel) in the persistent thread store
(`comms/threads/`); a `universal` bot is one session the Nexus mode-switches per
delivery (relaunch carries `--continue` memory), a `threaded`/`episodic` bot a
session per channel.

**Status:** transport up (`ngircd`, loopback, enabled at boot). The driver's brain
exists today as `pds anvil --firey` (§7) over a custom console; the bridge daemon
(generalize `pds-forge`, slice = one channel × artificers × firey) re-homes it onto
IRC. Full rationale in DESIGN-NOTES (g); build plan in
`comms/todo/open/nexus-irc-channels-spec.md`.

---

## 4. The uid-per-bot model

**Every bot that writes code or does nontrivial filesystem work is its own Unix
user.** Its home `/home/<bot>` is its brain; `soul.md` and `directions.md` are
its profile and dotfiles. The kernel — not a sandbox library — enforces what each
bot can read and write.

```
hephaestus   the forge       full sudo (the builder/fixer)          NOPASSWD ALL
brontes,     the cyclopes    own uids, SCOPED sudo (smiths)         narrow sudoers.d
 arges,                       — full-power coding peers of the forge
 steropes
tron         the guard       ZERO creds, read-only, own group       no sudo at all
topham       the conductor   orchestration, NO destructive power    runs the router
jane         the assistant   her service creds only                 no sudo
```

The mythic **names map to the privilege model**, and the roster reads *as* the
privilege map. **ROLES are the canonical key; names are the swappable default**
(`roles/<role>/` templates carry the privilege profile; you may name a `cyclops`
bot anything).

**The shared low-priv chatbot tier.** Stateless, episodic chatbots that never
touch the filesystem meaningfully — pure conversational personas (e.g. the
autophilosophers reciting from their souls) — do **not** each get a uid. They
share **one** low-privilege "nobody-tier" user (`pds-chat`), distinguished only by
their IRC nick and their brain directory. This keeps the uid space meaningful:
a uid means "this agent can act on the box."

**No bot ever runs as the human's login.** Each per-uid bot is supervised by
`pds-bot@<bot>.service` with `User=<bot>`, `Group=pseudodragonswarm`. Capability is
granted **only** via narrowly-scoped `/etc/sudoers.d/<bot>` drop-ins — the smith
gets exactly the commands its role needs, the guard gets none.

**The write rule (charter ruling 2).** "Who may write code" is not a policy
sentence, it's mode bits: **every bot writes only where its uid can write.**
Artificers are the only bots whose permissions reach the framework and the
host; a worker's write access is exactly its one project directory; an
engineer reads everything and writes nothing but its own brain and reports.
When a bot needs code written outside its reach, that is a *feature request
mailed to the owning artificer* — enforced by the kernel, requested by bmail.

---

## 5. Auth — one Unix account, one login (no shared secret)

Each bot runs as a **different uid** and must not read a peer's credential at
rest. The answer is the plainest Unix one: **each bot logs in for itself.** Its
credential lives only in its own home, owned by its own uid, and no bot ever holds
a copy of another's.

> **Retired detour — the keytab.** v0.2 first borrowed Kerberos: one master login,
> sealed `0600` per-bot copies, a renew timer (`pds auth --all`). It guarded
> at-rest reads but sealed the *wrong axis* — every copy shared **one rotating
> refresh token**, so any bot's refresh rotated the secret out from under the rest,
> and a single fan-out re-blasted every login at once. It fired for real (a bot ran
> `pds auth --all` and wiped the fleet's logins). The blast modes are now disabled
> (`auth --all/--redistribute/--from*/--import` → `die "RETIRED"`). See
> DESIGN-NOTES (d) for the full reasoning.

### 5.1 Per-bot login

`pds auth <bot>` launches the engine **as that bot's uid** with
`CLAUDE_CONFIG_DIR=/home/<bot>/.claude` (set by the engine adapter, §2.2); the human
runs `/login` once, the OAuth lands the bot's **own** credential at
`~/.claude/.credentials.json` (mode `0600`, owned by that uid). Its **own** refresh
token self-renews — no master, no fan-out, no renew timer. N bots = N logins: the
honest, one-time price of isolation. (Codex authenticates the same per-bot way via
`CODEX_HOME`; an Ollama-only bot needs no login at all.)

### 5.2 Shared-account tier (episodic chatbots)

The stateless `chatbot` tier shares one low-priv user (the "nobody-tier"), so
**one** `pds auth` covers all of them — one login, one account, by design, not a
shared secret fanned across many accounts.

### 5.3 Fleet health — `pds authall`

`pds authall` is **read-only**: it walks every claude bot and asserts each holds a
**distinct** token fingerprint (never the token itself — a `sha256` prefix), a
present refresh token, and a non-expired credential, then guides `pds auth <bot>`
for **only** the unhealthy ones. `pds doctor` rolls the same check in. The
self-healing is per-bot: one bad login is one bot's problem, never the fleet's.

---

## 6. Config & registry

### 6.1 `/etc/pseudodragonswarm/pds.conf` (KEY=VAL; valid EnvironmentFile)

```
SWARM_VARLIB=/var/lib/pseudodragonswarm
SWARM_RUN=/run/pseudodragonswarm
SWARM_SRV=/var/lib/pseudodragonswarm
GROUP=pseudodragonswarm
SWARM_HOST=lair                     # THIS machine's name in registry host terms (§0, §6.2);
                                    # /etc/pseudodragonswarm/hosts.tsv (host<TAB>ssh-dest)
                                    # gives the mail courier its routes (§3.4)
ENGINE=claude                       # claude | ollama | codex | gemini | aider
IRC_HOST=127.0.0.1
IRC_PORT=6667
ORCHESTRATOR_NICK=pds-conductor
DEFAULT_BUDGET=3                     # laps of the room if the human gives no $N
OLLAMA_HOST=http://127.0.0.1:11434  # used only when ENGINE=ollama
OLLAMA_MODEL=llama3.2:1b
SECRETS_BACKEND=pass
PASSWORD_STORE_DIR=/var/lib/pseudodragonswarm/secrets-store
GNUPGHOME=/var/lib/pseudodragonswarm/gnupg
```

### 6.2 `state/bots.tsv` (the registry)

One line per **persona**, `\t`-separated, comments with `#`. Seven columns:
`name` · `role` · `user` (Unix uid; repeats for the shared low-priv tier) ·
`plugin` (`-` for core) · `home` (the brain path, so home is decoupled from the
name — drives `pds relocate-brain`) · `mind` (§ below) · `host` (which machine
the bot lives on — `lair`, `cloud`, …; makes a bot's address global and drives
cross-machine mail, §3.4; absent/`-` = this machine, for single-box swarms):

```
# name       role        user         plugin   home                                   mind       host
hephaestus   sysadmin    hephaestus   core     brains/sysadmins/hephaestus_artificer  universal  lair
nephele      sysadmin    nephele      core     brains/sysadmins/nephele_artificer     universal  cloud
jane         assistant   jane         core     brains/personal/jane_assistant         universal  lair
sangha       assistant   sangha       core     brains/forum/sangha_philosopher        threaded   lair
socrates     chatbot     pds-chat     autophil (shared low-priv tier)                 episodic   lair
```

(`role` above is the live dogfood vocabulary — `sysadmin` / `assistant` / `chatbot`;
SPEC §9's `cyclops` / `guard` / `conductor` are the *idealized* role-name defaults.
The `mind` column is the new part.)

**`mind` — the scope of the continuous self** (a trinary; see DESIGN-NOTES (f)):

- **universal** — one mind system-wide (artificers, Jane): a single `--continue`
  session that remembers everything it has done everywhere.
- **threaded** — one mind per project (a Sangha per paper): shared memory across
  projects, a session (and desk) per project via the persona/instance model.
- **episodic** — a fresh self per conversation (the autophilosophers).

Instances are **not** rows here — the registry stays one row per persona; instances
are tracked by their desk dirs (`pds instances`).

### 6.3 `/etc/pseudodragonswarm/channels.conf`

```
# channel      topic                                   default_budget
#forge         "infra, building, sysadmin"             3
#council       "cross-bot deliberation"                4
#symposium     "the autophilosophers' dialogue"        6
```

### 6.4 `state/tools.tsv` (the tool registry)

The triad-completer: bots.tsv answers *who exists*, the tasks/ ledger answers
*what runs* (§8.1), tools.tsv answers ***what we can do***. Full design +
rationale: [docs/tool-registry.md](docs/tool-registry.md).

One line per tool, `\t`-separated, **generated — never hand-edited**. Columns:
`name` · `kind` (`daemon`|`cli`|`mcp`|`check`|`library`|`launcher`) · `stage`
(`prototype`|`blessed`|`deprecated`) · `owner` (a bots.tsv name, or `steve`) ·
`test` (repo-relative path(s); `-` = untested; `none:<reason>` = honest opt-out,
still counts as untested) · `path` · `what` (one line, ≤100 chars — the search
corpus).

Two sources merge into it, closing every drift channel structurally:

- **Scanned.** Each repo tool carries an in-file `#%` manifest block
  (`#% tool:` / `what:` / `kind:` / `owner:` / `test:` / `stage:`; sidecar
  `<name>.tool.toml` for binaries). `pds tools sync` walks `libexec/ bin/ lib/
  plugins/*/{libexec,tools}/`, parses the blocks, regenerates the registry and
  the bot-facing catalog `share/TOOLS.md`. **Deploy calls sync**, so the
  registry always reflects the deployed tree. A deployed executable with no
  manifest becomes an `owner: -` row — visible debt, not silence.
- **Declared.** `pds tool declare <path>` lets a bot register a `work/`
  prototype voluntarily (stage must be `prototype`, owner must be the caller).
  Nothing ever scans inside brains; the registry learns only what a bot chooses
  to show. Declarations carry zero test obligation — they exist so
  `pds tools search` finds a tool *before* someone builds its twin.

Verbs: `pds tools [list|search|show|sync]`, `pds tool
[declare|new|graduate|deprecate]`. `new` **refuses** to scaffold when search
finds a likely match (dedup at the moment of creation); `graduate`
(prototype → blessed, moves into the repo) **refuses** without a real `test:`.
The scaffold norm: **search before building; declare after building.**

---

## 7. The CLI — `pseudodragon <cmd>`

- **`init`** (root) — create `GROUP`; create the FHS dirs (`/opt` is the repo,
  install `/etc/pseudodragonswarm/*`, `/var/lib/pseudodragonswarm/*` setgid `2770`,
  `/run` via tmpfiles.d, copy `/opt/pseudodragonswarm/share/reference` → `/srv`);
  install + enable **ngircd** (loopback config); init secrets (gpg+pass under
  `/var/lib`); install systemd unit templates and `daemon-reload`; create the
  `topham`/`pds-conductor` orchestrator user and enable `pds-router.service`;
  symlink the CLI into `/usr/local/bin`.
- **`new-bot <nick> [role] [--engine E] [--model M] [--mind …]`** (root) — create
  the Unix user (own home, group `GROUP`); render `/home/<nick>/{soul.md,directions.md}`
  from `roles/<role>` (substitute `{{NAME}}`); install the role's `sudoers.d` drop-in
  (none for `guard`); append the row to `bots.tsv` (with `mind`, §6.2); `systemctl
  enable --now pds-bot@<nick>`. Then log it in for itself: `pds auth <nick>` (§5). A
  `chatbot` role reuses the shared low-priv uid instead of creating one.
- **`rm-bot <nick>`** — stop+disable `pds-bot@<nick>`; **move** the brain to
  `/var/lib/pseudodragonswarm/history/<nick>-<date>/` (never hard-delete); drop the
  roster line; leave the uid (reversibility).
- **`start|stop|restart|status [nick|--all]`** — `systemctl` on `pds-bot@<nick>`
  (+ `pds-router`).
- **`say <nick> "msg"`** — open a one-off exchange: the orchestrator joins a
  scratch channel, delivers one turn to `<nick>`, captures the reply, prints it,
  budget `$1`. (The shell-facing equivalent of speaking in-channel.)
- **`chat <channel> [$N] ["opening line"]`** — run a budgeted room conversation:
  set budget `N` laps, optionally seed an opening human line, let the serial
  orchestrator run until `{budget exhausted}`. Prints the transcript path.
- **`msg --from X --to Y "body"`** — durable Maildir mail (§3.4).
- **`inbox <nick> [--read]`** — list/print `/home/<nick>/Maildir/new`.
- **`bots`** — roster + each bot's `pds-bot@<nick>` `is-active` + IRC-joined state.
- **`auth <bot>`** — log **that bot** in (its own uid, its own OAuth, its own
  `0600` credential). The only auth write-path; the keytab blast modes are retired
  (§5).
- **`authall`** — read-only fleet health: distinct token fingerprint per bot,
  refresh-token present, not expired; guides `pds auth <bot>` for the unhealthy.

**Persona / instance (the "a Sangha per paper" model — §6.2 `mind`):**

- **`spawn <persona> --project <proj>`** (root) — point a persona at a project: make
  the desk `projects/<proj>/.bots/<persona>/` (`2750`, persona-owned); if the project
  is multi-persona, ensure the `proj-<proj>` setgid group on the shared files; write
  the desk's `instance.conf`; serve on-demand. No new user, no new login.
- **`attach <persona>@<proj>`** (or `<persona> --project <proj>`) — open that
  instance's room (HOME = the persona's shared mind, cwd = the desk). From inside a
  project dir, `pds attach <persona>` infers `<proj>` from the cwd and auto-spawns a
  `threaded` persona's desk if absent.
- **`instances`** — enumerate live desks (instances are desk dirs, not registry rows).
- **`archive-project <proj>`** — `mv` the project (and its desks) to `history/`
  (move-not-delete; the personas' shared minds persist).
- **`mind <bot> [universal|threaded|episodic]`** — read/set a persona's `mind` (§6.2).

**Steve↔bots work & threads:**

- **`anvil [--firey] [--thread <name>]`** — the artificer workshop: full-power,
  async, parallel; Steve dispatches each turn (no bot↔bot). Persists to
  `comms/threads/<name>/{log,reads}` (per-(bot,thread) read-pointers); survives
  disconnect. *(This brain re-homes onto IRC channels via the Nexus bridge — §3.5.)*
- **`threads`** — list the persistent thread store.
- **`say <nick>`** / **`chat <channel>`** / **`msg`** / **`inbox`** — as above.
- **`logs <bot|persona@proj>`** — the durable per-session stderr log (`pds-bot-run`
  tees it) plus `journalctl -u pds-bot@<nick>`.
- **`relocate-brain <bot> brains/<group>/<dir>`** — move a brain to a legible path;
  the registry's `home` column (§6.2) keeps the name decoupled from the path.
- **`plugin add <dir>` / `plugin list`** — read `plugin.toml`; copy its `roles/*`
  into `/opt/pseudodragonswarm/roles`; `new-bot` each declared bot; install `tools/*`
  → `/usr/local/bin`.
- **`doctor`** — verify: group + FHS dirs + perms; ngircd reachable on
  loopback; orchestrator joined; each bot service active and IRC-joined; **each
  claude bot holds its own valid, non-expired credential with a distinct
  fingerprint** (= `authall`); secrets round-trip; engine reachable. Exit nonzero on
  any failure.

---

## 8. systemd units

- **`pds-router.service`** — `User=topham`, `Group=pseudodragonswarm`,
  `EnvironmentFile=/etc/pseudodragonswarm/pds.conf`,
  `ExecStart=/opt/pseudodragonswarm/libexec/pds-router`, `Restart=always`,
  `SyslogIdentifier=pds-router`. The serial orchestrator; connects to ngircd as
  `pds-conductor`.
- **`pds-bot@.service`** — `User=%i`, `Group=pseudodragonswarm`, the EnvironmentFile,
  `ExecStart=/opt/pseudodragonswarm/libexec/pds-bot-run %i`, `Restart=always`,
  `RestartSec=2`, `SyslogIdentifier=pds-bot@%i`. `pds-bot-run` calls
  `engine resume <bot>` to bring up the bot's session and keeps it alive.
- **`ngircd.service`** — the distro package; configured loopback-only.
- **`pds-mindmap-commit.timer`** + **`.service`** — periodically `git commit` each
  persona's mindmap (author = the persona), so a continuous mind has a revertible
  timeline. (There is **no** auth-renew timer: per-bot login self-renews, §5.)

Each per-uid bot is supervised exactly once (the "one supervised process per bot"
invariant). The orchestrator is the **only** component that dispatches turns; bot
services only keep their own session alive and joined to their channels.

### 8.1 Scheduling — systemd does, git knows (charter ruling 7)

Two layers, never merged:

- **The engine — systemd timers.** Every recurring job (backups, corpus
  ingest, sweeps, briefings, transcript downloads) is a
  `pds-<job>.timer` + `.service` pair with `Persistent=true`, on whichever
  machine does the work. This is the rock-solid layer: forty years of cron
  semantics, survives reboots, logs to journald. **Anything that can be
  automated is automated here — a bot only appears in a job when the job
  needs judgment.** A scheduled job that needs a bot calls `pds wake <bot>`
  (§2.4) and delivers its task by bmail or a turn — it never spawns a fresh
  session.
- **The truth — the task ledger.** A small git repo on the Lair
  (`/var/lib/pseudodragonswarm/tasks/`): one file per standing assignment —
  what the job is, which bot or timer owns it, which machine, when it should
  run. All three machines can read it; artificers commit to it when they add
  or change a job.
- **The audit — Scotty.** Scotty's sweep diffs ledger-vs-reality in both
  directions: a ledger entry with no live timer (or a timer whose last run
  failed/never fired) is a failure; a live timer with no ledger entry is
  drift. Either way it's a Telegram alert and a dashboard line.

### 8.2 The test ratchet — every blessed tool answers for itself

The registry (§6.4) is also the test contract: a tool's `test:` field is a
promise, and the promise is audited hourly.

- **`tests/run manifest`** runs every test declared in tools.tsv, so
  manifest-declared coverage and the classic suite are the same green.
- **Scotty check `tool-coverage`** — every `blessed` tool must carry a real
  `test:`. Any missing → **degraded**, evidence line = the count + first names
  (`"31 blessed tools untested: pds-mail-courier, …"`). Amber from day one, no
  grandfather clause, never red on its own: a ratchet, not a siren. The count
  only moves down, because `pds tool graduate` refuses untested entrants.
- **`pds selfcheck` check `registry-fresh`** — the deployed tree and tools.tsv
  agree (catches hand-edits and skipped syncs).
- `prototype` and `deprecated` tools are **exempt** — declaring a prototype
  must never punish the honesty the registry asks for.

---

## 9. Roles (defaults; the privilege map)

`roles/<role>/{soul.md,directions.md}`, `{{NAME}}` placeholder, lean souls.
The charter's **five bot types** map onto the privilege roles like so —
type is *what the bot is for*, role is *what its uid can do*:

| charter type | role(s) | privilege shape |
|---|---|---|
| Artificer | `cyclops` / forge | own uid, scoped (or full) sudo — the only uids that reach the framework |
| Engineer | `guard`, `engineer` | reads everything, writes nothing but its own brain + reports |
| Assistant | `assistant` | its own service creds only; sleeps when idle (§2.4) |
| GPP | `chatbot` | shared low-priv `pds-chat` uid; a nick and a corpus, no reach |
| Researcher | `researcher` | own uid; brings knowledge home via `pds ingest` (the spool does the privileged work); no other reach |
| Worker | `worker` | own uid; write access = exactly one project directory |

- **`cyclops`** — full-power coding peer (own uid, scoped sudo): builder/fixer.
  (`hephaestus` is the forge variant with full sudo.)
- **`guard`** — Tron: zero creds, read-only, own group, never fixes — finds and
  reports. Never given a credential.
- **`engineer`** — Scotty: reliability watchdog; runs the check sweep + the
  ledger audit (§8.1); alerts over Telegram; verdict-only sudo wrappers at most.
- **`conductor`** — Topham: runs orchestration logic on the router; no destructive
  power.
- **`assistant`** — Jane: local helper with *only* her own service creds.
- **`chatbot`** — stateless conversational persona on the shared `pds-chat` uid
  (the autophilosophers' base role).
- **`researcher`** — Keyhoe/Swanson: hunts information, files it locally with
  provenance. Its one verb is `pds ingest <resource> --corpus <name>` — a bot
  call drops a spool request (`spool/ingest/`, group-writable) and the
  `pds-ingest.path` unit fires the root worker: fetch -> convert (yt-dlp subs,
  pdftotext, faster-whisper for audio, stdlib web extract) -> gateway-safe
  embed (bge-m3, provenance metadata) -> result mail to the requester. No
  sudo anywhere: the spool is the privilege boundary.
- **`worker`** — a project-specific bot ("the website bot", "the book bot"):
  own uid, member of that one project's group, write access to that project
  dir and its own brain, nothing else. The write rule (§4) IS its leash.

---

## 10. Plugins — `plugins/<name>/plugin.toml`

```
name = "autophilosophers"
description = "a moderated philosophical forum on #symposium"
[bots]
socrates  = "socrates"     # value = role dir under this plugin's roles/ (a chatbot)
aristotle = "aristotle"
gautama   = "gautama"
[channels]
symposium = "the autophilosophers' dialogue"
[tools]
symposium = "tools/symposium"
```

The flagship example: `symposium "<question>"` opens `#symposium` with a budget,
seeds the question, and lets the serial orchestrator run the philosophers
round-robin via `{OVER}` until the budget is spent — a real multi-voice dialogue
with **zero external deps**, demonstrating the whole transport.

---

## 11. Definition of done (the goal)

On a clean Debian/Ubuntu box:

1. `pds init` stands up ngircd (loopback), the FHS layout, the
   orchestrator, and `doctor` goes green.
2. `pds auth <bot>` logs **each** bot in for itself — its own `0600`,
   correctly-owned credential with a distinct fingerprint; `pds authall` / `doctor`
   confirm every bot is independently healthy (no shared secret).
3. The three **cyclopes** (own uids each) join `#forge` and hold a reliable,
   budgeted conversation: the serial orchestrator dispatches one turn at a time,
   each bot ends on `{OVER}`, `{OVER: nick}` directs the floor, and the
   conversation **stops on its own** at `{budget exhausted: N laps}` — no races,
   no runaway.
4. A human typing into `#forge` interrupts the rotation and is answered.
5. `pds plugin add autophilosophers` then `symposium "<q>"` produces a
   real multi-voice dialogue on the shared low-priv tier.
6. Every turn is in `journald` (per bot) and the human-readable transcript;
   nothing the framework does requires a credential printed to a terminal, a
   token in a URL, or any custom protocol the kernel and IRC don't already
   provide.

All on free, local, battle-hardened parts — **the OS is the framework; the router
is the only thing we wrote.**
```
