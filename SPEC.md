# Pseudodragon Swarm — implementation spec (v0.2, "a swarm is a Unix machine")

A multi-bot "swarm" of persistent AI-agent processes, each one a **Unix user**
on one box, talking on a **local IRC server**, turn-taking by the radio
operators' proword **{OVER}**, driven by a **single serial orchestrator**. The
brains are AI command-line tools (Claude Code first; Ollama, Codex, Gemini,
aider next) wired in through small **adapters**. Identity, isolation, audit,
layout, and survival are delegated to the kernel and the filesystem hierarchy —
**the OS is the framework**. The only custom software is **the router**.

## The four design laws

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
   Shared credential = the **Kerberos keytab** model.
3. **The router is the only custom software.** Its job is to wire AI CLI agents
   into the Unix machine and onto IRC. It is an **adapter registry**: each
   engine is a small adapter implementing a fixed **6-verb** task set. "Give me
   any AI CLI that does these six things and I make it a citizen of a Unix swarm
   that talks on IRC."
4. **uid-per-bot.** Every bot that writes code or does nontrivial filesystem
   work gets its own uid; its home **is** its brain. Stateless episodic chatbots
   share one low-priv "nobody-tier" user. No bot ever runs as the human's login.

**Hard rules:** stdlib only (bash + python3 stdlib), no `pip` installs. No
spaces in paths. Everything idempotent. Move-don't-delete. Free + battle-hardened
deps only: `bash`, `python3`, `systemd`, `ngircd`, `pass`/`gnupg`, `tmux`,
`git`, `jq`, `coreutils` — plus whichever AI CLI you choose as an engine.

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
  libexec/pds-keytab               keytab fan-out + renewal (bash)
  roles/<role>/                   soul.md + directions.md templates ({{NAME}})
  plugins/<plugin>/               plugin.toml + roles/ + tools/
  systemd/                        unit templates (installed to /etc/systemd/system)
/usr/local/bin/pseudodragonswarm     -> /opt/pseudodragonswarm/bin/pds

/etc/pseudodragonswarm/              CONFIG  (root-owned; world-readable except secrets)
  pds.conf               KEY=VAL; also a valid systemd EnvironmentFile
  roster.tsv                      the registry: nick<TAB>role<TAB>uid<TAB>engine<TAB>channels
  channels.conf                   IRC channel definitions (name, topic, default budget)
  keytab.d/<bot>.seal             per-bot SEALED master-credential copy (mode 0600, see §5)

/home/<bot>/                    A BOT'S BRAIN  (owned by its uid, mode 0750)
  soul.md  directions.md          identity (profile) + operating directives (dotfiles)
  .claude/                        engine state: .credentials.json (sealed copy), settings.json,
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
  `CLAUDE_CONFIG_DIR` points Claude Code at the bot's own `.claude` (its sealed
  credential copy lives there, §5). The `while` loop is the in-tmux respawn. The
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
  the keytab pattern via `CODEX_HOME` instead of `CLAUDE_CONFIG_DIR`. This is the
  proof that a *better*-behaved CLI is *easier*, not harder, to make a citizen.
- **Gemini / aider** (long-lived TUI, like Claude Code): the tmux-pane pattern of
  §2.2; `capture` tails whatever structured output that CLI emits (JSON stream or
  stdout), `turn_complete` on its end-of-turn signal.

The promise holds: **implement these six verbs and your AI CLI becomes a citizen
of the swarm.**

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

---

## 5. The keytab auth model (one login, sealed copies, renewal)

The engines (Claude Code especially) authenticate with a single human login, but
each bot runs as a **different uid** and must not read a peer's credential at
rest. We solve this exactly the way Kerberos solved shared service credentials:
**one master credential, sealed per-principal copies, a renewal timer.** Claude
Code's credential is a plain file (`~/.claude/.credentials.json`), so the keytab
model works mechanically.

### 5.1 One login → master credential

The human logs in **once** (the engine's normal OAuth/device flow), producing the
**master credential**. It is stored once, root-owned, mode `0600`, under
`/etc/pseudodragonswarm/keytab.d/master.cred`. No bot can read it.

### 5.2 Sealed per-bot copies (the fan-out)

`libexec/pds-keytab fan` distributes a **sealed copy** to each bot:

```
for bot in $(roster nicks); do
    install -o "$bot" -g "$bot" -m 0600 \
        /etc/pseudodragonswarm/keytab.d/master.cred \
        /home/$bot/.claude/.credentials.json
done
```

Each copy is **owned by that bot's uid, mode 0600** — so **no bot can read a
peer's credential at rest**; the kernel is the bouncer. `CLAUDE_CONFIG_DIR=/home/<bot>/.claude`
(set by the engine adapter, §2.2) makes each bot use its own sealed copy. This is
the keytab: one secret, many least-privilege principals, each holding only its own.

### 5.3 Renewal (the krenew timer)

A `systemd` timer, `pds-keytab-renew.timer`, periodically runs
`pds-keytab refresh`, which:

1. refreshes the **master** credential (the engine's token refresh against
   `master.cred`), then
2. **re-fans** the sealed copies (§5.2) so every bot gets the new token.

This is the swarm's `krenew`: the master is kept live and re-distributed before
expiry, with no per-bot re-login. If the master ever cannot refresh, the timer
logs to journald and the next `pds doctor` flags it.

**Engines are first-class and swappable here too.** The keytab path is for
file-credential engines (Claude Code). An Ollama-only swarm needs no keytab at
all (`SECRETS_BACKEND`/engine handle it), and the one launcher seam (the engine
adapter) means any tmux-able CLI drops in without touching this model.

---

## 6. Config & registry

### 6.1 `/etc/pseudodragonswarm/pds.conf` (KEY=VAL; valid EnvironmentFile)

```
SWARM_VARLIB=/var/lib/pseudodragonswarm
SWARM_RUN=/run/pseudodragonswarm
SWARM_SRV=/var/lib/pseudodragonswarm
GROUP=pseudodragonswarm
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

### 6.2 `/etc/pseudodragonswarm/roster.tsv` (the registry)

One line per bot, `\t`-separated, comments with `#`:

```
# nick        role        uid          engine   channels
hephaestus    cyclops     hephaestus   claude   #forge,#council
brontes       cyclops     brontes      claude   #forge
tron          guard       tron         claude   #council
topham        conductor   topham       claude   #forge,#council,#symposium
socrates      chatbot     pds-chat      claude   #symposium
```

`uid` may repeat for the shared low-priv tier (e.g. every `chatbot` row → `pds-chat`).

### 6.3 `/etc/pseudodragonswarm/channels.conf`

```
# channel      topic                                   default_budget
#forge         "infra, building, sysadmin"             3
#council       "cross-bot deliberation"                4
#symposium     "the autophilosophers' dialogue"        6
```

---

## 7. The CLI — `pseudodragon <cmd>`

- **`init`** (root) — create `GROUP`; create the FHS dirs (`/opt` is the repo,
  install `/etc/pseudodragonswarm/*`, `/var/lib/pseudodragonswarm/*` setgid `2770`,
  `/run` via tmpfiles.d, copy `/opt/pseudodragonswarm/share/reference` → `/srv`);
  install + enable **ngircd** (loopback config); init secrets (gpg+pass under
  `/var/lib`); install systemd unit templates and `daemon-reload`; create the
  `topham`/`pds-conductor` orchestrator user and enable `pds-router.service`;
  symlink the CLI into `/usr/local/bin`.
- **`new-bot <nick> [role] [uid]`** (root) — create the Unix user (own home, group
  `GROUP`); render `/home/<nick>/{soul.md,directions.md}` from `roles/<role>`
  (substitute `{{NAME}}`); install the role's `sudoers.d` drop-in (none for
  `guard`); seal the bot's credential copy (`pds-keytab fan` for one bot);
  append to `roster.tsv`; `systemctl enable --now pds-bot@<nick>`. A `chatbot`
  role reuses the shared `pds-chat` uid instead of creating one.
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
- **`auth [--all]`** — the keytab: log in once (master), then fan sealed copies
  to every (or one) bot; idempotent. (`pds auth --all` is the proven
  command — it logs in once and seals a `0600` copy into each bot's `.claude`.)
- **`plugin add <dir>` / `plugin list`** — read `plugin.toml`; copy its `roles/*`
  into `/opt/pseudodragonswarm/roles`; `new-bot` each declared bot; install `tools/*`
  → `/usr/local/bin`.
- **`logs <nick>`** — `journalctl -u pds-bot@<nick>` (journald is the log).
- **`doctor`** — verify: group + FHS dirs + perms; ngircd reachable on
  loopback; orchestrator joined; each bot service active and IRC-joined; the
  keytab master refreshable and every sealed copy present + `0600` + correctly
  owned; secrets round-trip; engine reachable. Exit nonzero on any failure.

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
- **`pds-keytab-renew.timer`** + **`pds-keytab-renew.service`** — periodic
  `pds-keytab refresh` (§5.3).

Each per-uid bot is supervised exactly once (the "one supervised process per bot"
invariant). The orchestrator is the **only** component that dispatches turns; bot
services only keep their own session alive and joined to their channels.

---

## 9. Roles (defaults; the privilege map)

`roles/<role>/{soul.md,directions.md}`, `{{NAME}}` placeholder, lean souls:

- **`cyclops`** — full-power coding peer (own uid, scoped sudo): builder/fixer.
  (`hephaestus` is the forge variant with full sudo.)
- **`guard`** — Tron: zero creds, read-only, own group, never fixes — finds and
  reports. Never given a credential.
- **`conductor`** — Topham: runs orchestration logic on the router; no destructive
  power.
- **`assistant`** — Jane: local helper with *only* her own service creds.
- **`chatbot`** — stateless conversational persona on the shared `pds-chat` uid
  (the autophilosophers' base role).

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
2. `pds auth --all` logs in **once** and seals a `0600`, correctly-owned
   credential copy into each bot's `.claude` (the keytab) — verified by `doctor`.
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
