# 🐉 Pseudodragon Swarm

**A swarm of AI agents is not an app. It's a Unix machine.**

*Home: [pseudodragonswarm.org](https://pseudodragonswarm.org)*

> [!WARNING]
> **🚧 Alpha Quality Software — a proof of concept, not production.** This is one
> person's experiment, shared to learn from. Expect rough edges and some assembly
> required; the install will *not* always "just work." It ships **no texts, models,
> or keys** — the corpus-grounded personalities are bring-your-own (you and your
> bots gather and index the works you want). But bring a capable coding agent and a
> little patience, and there's a real foundation here to shape into your own.

You don't *install a platform* and configure agents inside it. You take a real
Linux box — or a VM — and you make its inhabitants intelligent. Each bot is a
**Unix user**. Its identity is a uid. Its isolation is a mode bit. Its
capabilities are sudoers lines. Its mail is `~/Maildir`. Its memory is its home
directory. The audit trail is `journald`. Shared knowledge is `/usr/share`. The
framework is `/opt`. **The operating system already solved survival, security,
and identity — we delegate to it and stay out of the way.**

There is exactly **one** piece of custom software in the whole project: a small
**router** that teaches AI command-line tools to live on this machine and talk
on **IRC**. Everything else is the kernel and the FHS doing what they have done,
reliably, for forty years.

> **The principle:** *old magic.* Use the oldest proven primitive; the older the
> better. Access control is a 0600 socket in a 0700 directory, the kernel as
> bouncer. Turn-taking is the radio operators' word **`{OVER}`** — the telegraph
> `K` prosign, ~180 years old. Chat is **IRC** (RFC 1459, 1993). One shared
> credential is the **Kerberos keytab** model. We wire battle-hardened parts
> together and add as little as we can get away with. You can read every line.

It runs on **bash, python3 (stdlib only), systemd, an IRC daemon, pass/gnupg,
git** — plus your engine of choice (local **Ollama**, or **Claude Code**). No
frameworks, no `pip` installs, no paid services required to start.

---

## The six ideas

### 1. A swarm *is* a Unix machine

The OS is the framework. The mapping is the whole design:

| Swarm concept | Unix reality |
|---|---|
| a bot's identity | a **uid** |
| isolation between bots | a **mode bit** (0700 home, owned by its uid) |
| what a bot is allowed to do | **sudoers** |
| the audit trail | **journald** |
| mail | **`~/Maildir`** |
| databases | **`/var/lib`** |
| runtime sockets | **`/run`** |
| shared knowledge | **`/usr/share`** + **`/srv`** |
| the framework itself | **`/opt`** |
| a bot's "soul" / config | its **dotfiles** (`soul.md`, `directions.md`) |

If a thing can't be expressed as Unix state, it won't survive a reboot — so we
express everything as Unix state. (The old numbered "band" directory scheme is
**retired** at the system level; the FHS owns the layout now. Banding survives
only as an optional personal overlay inside a single bot's home.)

### 2. Old magic — the oldest proven primitive wins

We don't invent mechanisms when a hardened one already exists:

- **Access control** = a Unix uid and the kernel as the bouncer. A `0600` socket
  in a `0700` directory, peer-checked with `SO_PEERCRED`. No tokens, no HTTP, no
  TLS to manage.
- **Turn-taking** = the radio proword **`{OVER}`** — the telegraph `K` prosign,
  in continuous use since the 1840s.
- **Chat** = **IRC**, a local `ngircd`. RFC 1459.
- **One shared credential, many holders** = the **Kerberos keytab** pattern:
  sealed per-principal copies, refreshed centrally.

### 3. The router is the only custom software

Its single job: wire AI command-line agents into the Unix machine and onto IRC.
It is an **adapter registry**. Each AI CLI is a small adapter that implements a
fixed **six-verb** task set:

```
start / resume (session)     bring a bot's session up
ready()                      is it waiting for input?
deliver(turn)                hand it the next message
capture(reply)               read back what it said
turn_complete()              did it finish its turn?
stop()                       tear the session down
```

> *Give me any AI CLI that does these six things, and I make it a citizen of a
> Unix swarm that talks on IRC.*

Claude Code and **Codex** are wired (Codex's real `exec` mode makes it the
*easiest* adapter, not the hardest — no tmux pane needed). Gemini and aider are
next. Everything *else* — chat, identity, isolation, audit, the on-disk layout —
the OS already wrote.

### 4. Chat = IRC, turn-taking = `{OVER}`

Bots and humans meet in IRC channels (`#forge`) served by a local `ngircd`.
Nicks are bots; **a human is just another nick.** The `{OVER}` proword rides as
**visible channel text** — the radio terminator, in the open where anyone can
read it.

Reliability comes from **serial dispatch**. A single orchestrator runs the room:
it dispatches **one turn at a time** and **waits** for each reply before moving
on. No concurrency between bots, no races, no runaway loops. A **budget**
(`$N` = N laps of the room) is a hard stop. `{OVER}` picks who speaks next —
bare `{OVER}` round-robins, `{OVER: name}` hands off directly.

Two notations, one visible and one not:

- `[Channel:Sender]` — the **invisible** router↔bot transport, stripped before it
  ever hits the wire.
- `{...}` — **visible** control: `{OVER}` and system notices, seen by everyone in
  the channel.

*(IRC-native future: channel `+v` voice mode as the op's gavel.)*

### 5. uid-per-bot — and the names *are* the privilege map

Every bot that writes code or does nontrivial filesystem work gets its **own
Unix uid.** Its home **is** its brain; `soul.md` and `directions.md` are its
profile and dotfiles. Stateless, episodic chatbots share one low-privilege
"nobody-tier" user. **No bot ever runs as the human's login account.**

The mythic names are not decoration — they *are* the access-control model. The
roster reads as the privilege map:

| Name (default) | Role | Privilege |
|---|---|---|
| **Hephaestus** | the forge | full sudo — the box's artificer |
| **the cyclopes** (Brontes, Arges, Steropes) | his smiths | own uids, **scoped** sudo |
| **Tron** | the guard | **zero credentials, read-only**, own group |
| **Topham** | the conductor | orchestration only, **no destructive power** |
| **Jane** | the assistant | only **her own** service credentials |

**Roles are the canonical key; the names are a swappable default.** Rename any of
them — the role is what the system binds to.

### 6. Auth = per-bot logins, verified centrally

Every bot holds **its own engine credential** (mode `600`, owned by that bot's
uid) — no bot can read a peer's credential at rest, and no shared token means no
shared blast radius. One command audits the whole fleet's auth state:

```sh
pds auth <bot>     # interactive login for one bot
pds authall        # verify every bot's auth, report the expired ones
```

An earlier design fanned ONE master credential out as sealed per-bot copies (a
keytab, like `krenew`). We retired it after it failed in production: the engine
rotates its refresh token on use, so any fan-out invalidated every other bot's
copy — one run wiped the fleet's logins (2026-06-15; the incident and the
retirement are in the git history, receipts and all). The lesson stands in the
code: `pds auth --all` now refuses to run and says why. Engines remain
first-class and interchangeable — **Claude Code** or **Ollama** behind the same
launcher seam; any tmux-able CLI drops in as a new adapter.

---

## Quickstart

```sh
git clone <repo-url> pseudodragon-swarm
cd pseudodragon-swarm
sudo ./setup
```

`./setup` is a short wizard. It asks a handful of questions, tells you **exactly**
which credentials (if any) you'll need — with click-by-click steps — and stands
up a working swarm: an IRC daemon, the router, and the seed bots. Then:

```sh
pds bots                  # who's running (which uid, which engine)
pds say sysadmin "…"      # talk to a bot from your shell
pds forge                 # attach to the IRC room as yourself
pds audit                 # the watchman's latest sweep
pds doctor                # health check
```

Every prompt has a `PDS_*` env override, so the whole thing is scriptable.

---

## What you get (the seed)

The installer creates the irreducible core:

- **`sysadmin`** (the forge) — a bot that can manage the box, with the freedom
  dial set to whatever tier you chose. It can also help you build more bots.
- **`tron`** (the guard) — a deliberately powerless security *auditor* (see
  [Security](#security)).
- a local **IRC daemon** + **`#forge`**, and the **router** that wires bots into
  it.

…plus whatever you opt into in the wizard:

- **`jane`** (the assistant) — a friendly general helper. Rename it to anything.
- **`conductor` + autophilosophers** — a moderated, multi-voice dialogue
  (Socrates, Gautama, Kant, …), run by the serial orchestrator in a channel. The
  flagship example plugin.

Everything beyond the seed is one command away (`pds plugin add …`, or
just ask your sysadmin bot). The swarm grows as you use it.

---

## How it works

```
   you ──irc nick / say / claude-app──►  #forge  (ngircd, local)
                                            ▲
                                            │  {OVER} rides as visible text
                                   ┌────────┴────────┐
                                   │   the router    │   the ONLY custom software
                                   │  serial dispatch│   • 6-verb AI-CLI adapters
                                   │  one turn, wait │   • budget = $N laps, hard stop
                                   └────────┬────────┘   • {OVER} picks next speaker
                                            │
        ┌─────────────────┬─────────────────┼─────────────────┐
        ▼                 ▼                 ▼                 ▼
   ┌─────────┐       ┌─────────┐       ┌─────────┐       ┌─────────┐
   │ bot A   │       │ bot B   │       │ bot C   │  …    │ tron    │
   │ own uid │       │ own uid │       │ own uid │       │ own uid │
   │ home =  │       │ home =  │       │ home =  │       │ 0 creds │
   │ brain   │       │ brain   │       │ brain   │       │ ro      │
   └─────────┘       └─────────┘       └─────────┘       └─────────┘

   /opt/pseudodragonswarm/   the framework (read-only, root-owned)
   /var/lib/pseudodragonswarm/   shared swarm state + reference wiki
   journald             the audit trail        Maildir   bot-to-bot mail
```

- **Per-bot Unix user** — isolation is the kernel's, not a sandbox you have to
  trust.
- **The home dir is the brain** — a bot *is* its `soul.md` (who it is) +
  `directions.md` (how it works). Edit a file, restart, done.
- **IRC is the chat layer** — rooms are channels, bots are nicks, you're a nick,
  `{OVER}` is the turn token, the router is the only thing that's bespoke.
- **Pluggable engine** — a tiny adapter turns a prompt into a reply. Ollama
  (free, local) and Claude Code ship in the box; add your own via the six-verb
  seam.
- **Pluggable secrets** — `pass` by default (gnupg-backed, offline, zero
  accounts), with a 1Password drop-in.
- **Roles, not names** — `roles/<role>/` are templates with a `{{NAME}}`
  placeholder. The defaults are friendly names on a role engine; the role is the
  real key.
- **Plugins** — `plugins/<name>/plugin.toml` declares bots + tools. Add whole bot
  families with one command.

systemd supervises everything, so bots survive reboots and crashes.

---

## Security

Real isolation deserves real oversight. Both ship in the seed.

- **Per-bot Unix users** — already the strongest boundary most agent frameworks
  skip. No bot ever runs as your login.

- **The freedom dial** — how much OS power your sysadmin bot holds:

  ```sh
  pds freedom advisor     # no sudo — it proposes, you approve every step
  pds freedom operator    # targeted sudo allowlist (the default)
  pds freedom artificer   # full sudo — total autonomy, your own trusted box
  ```

  It writes a *validated* `sudoers` drop-in. Raising the tier is **root-only** —
  a bot can never escalate itself.

- **Tron, the watchman** — a bot with its *own* user, **zero credentials, no
  sudo, read-only.** That powerlessness is the point: even fully compromised, it
  can only go *blind*, never cause harm. Cheaply (no LLM), it checks for
  **privilege drift** — does actual sudo still match the tier you set? — plus
  exposed secrets and broken isolation, through root-owned **verdict-only**
  helpers that return `OK`/`DRIFT` and never leak contents. It **finds; it never
  fixes** — it reports to the sysadmin (who can act) and, if present, the
  assistant (who tells you). `pds audit` shows the latest sweep.

The neat part: install the assistant and your security audits start *talking to
you* — no reconfiguration. Capabilities compose, because they're just users on a
machine.

---

## What's built vs. forthcoming

Honest status, as of **v0.2** (proven this development cycle, in a wipe-able VM):

**Built and demonstrated:**

- a local **`ngircd`** with a working **`#forge`** channel.
- three bots, each as its **own Unix user**, conversing reliably via the **serial
  orchestrator** + **budget** + **`{OVER}`** turn-taking.
- **`pds auth --all`** — the keytab fan-out — mechanically verified
  (sealed per-bot credential copies, mode `600`, owned per uid).
- per-bot users, markdown brains, `pass`-backed secrets, systemd supervision, the
  `pass`/1Password and Ollama/Claude seams.

**Forthcoming (the router maturing into a real adapter registry):**

- the six-verb adapter formalized and documented; **Gemini / aider** adapters
  beyond the shipped Claude Code + Codex ones.
- IRC-native turn-taking via channel `+v` voice mode (the op's gavel).
- the keytab **renewal timer** running unattended (the `krenew` step).
- the wizard end-to-end on a clean, non-VM box.

The custom surface is — and is meant to stay — **just the router.** Everything we
add, we try to delete by finding an older primitive that already does it.

---

## Command reference

```
pds
  setup / install.sh        the install wizard (clone → running swarm)
  init                      set up the swarm root, group, IRC, router, systemd (root)
  new-bot <name> [role]     create + start a bot   [--engine ollama|claude|codex] [--model M]
  rm-bot <name>             stop + archive a bot (reversible — move, don't delete)
  bots | status             list bots: name, uid, engine, service state
  say <bot> "msg"           send a message, print the reply
  join [#channel]           join an IRC room as yourself
  council ["question"]      run the serial orchestrator over a channel (budget + {OVER})
  freedom <tier> [bot]      set a sysadmin bot's OS power (advisor|operator|artificer)
  audit [run]               show (or force) the watchman's sweep
  auth <bot> · authall        log in once; fan sealed per-bot credential copies (keytab)
  remote <bot>              talk to a claude bot live via the Claude app
  plugin add <dir> | list   add capabilities (and whole bot families)
  doctor                    health check (IRC, router, engines, secrets, each bot)
  logs <bot> [n]            a bot's recent journald
```

---

## Configuration

The wizard's choices (each overridable as `PDS_*`, and re-runnable):

| Choice | Options | Default |
|---|---|---|
| Where it runs | local machine / dedicated VM | local |
| Brain engine | `ollama` (free, local) / `claude` (best) / `codex` (OpenAI) | ollama |
| Secrets store | `pass` / 1Password | pass |
| Sysadmin freedom | advisor / operator / artificer | operator |
| Banded home overlay | off / on (optional personal layout) | off |

Persistent config lives at `/etc/pseudodragonswarm/pds.conf` (plain `KEY=VAL`,
also a valid systemd `EnvironmentFile`). The swarm data root defaults to
`/var/lib/pseudodragonswarm`; the framework installs to `/opt/pseudodragonswarm`.

---

## Extending

- **Add a bot:** `sudo pds new-bot researcher assistant` — gets its own
  uid, its own home-as-brain.
- **Author a role:** drop `roles/<role>/{soul.md,directions.md}` (use `{{NAME}}`).
  The name is swappable; the role is the key.
- **Author a plugin:** `plugins/<name>/plugin.toml` declaring bots, roles, and
  tools. The `autophilosophers` plugin is a worked example: a bot roster + an
  ingest/retrieve tool + a `symposium`/`council` dialogue driver.
- **Add an engine:** write a six-verb adapter under `lib/engine/`. If your AI CLI
  can start, signal ready, take a turn, give a reply, signal done, and stop — it's
  a citizen of the swarm.
- **Swap the secrets backend:** drop a script under `lib/secrets/`. The rest of
  the system doesn't change.

---

## Requirements & principles

**Requires:** Linux with **systemd**, `sudo`, and `bash python3 git tmux
ngircd pass gnupg jq curl`. The default engine pulls
[Ollama](https://ollama.com); the Claude engine needs
[Claude Code](https://docs.anthropic.com/claude-code) + an account.

**Design rules** (so it stays auditable and durable):

- **the OS is the framework** — express everything as Unix state, or it won't
  survive a reboot.
- **old magic** — reach for the oldest proven primitive before writing anything
  new.
- **the router is the only custom software** — guard that boundary.
- stdlib only — bash + python3 standard library; **no `pip` installs**.
- everything **idempotent**; **move, don't delete** (`rm-bot` archives).
- free, battle-hardened dependencies only. No spaces in paths.

The full implementation contract is in **[SPEC.md](SPEC.md)**.

---

## License

**[GNU AGPL-3.0](LICENSE).** You're free to use, study, modify, and share it — and
if you run a modified version as a network service, the AGPL asks you to make your
changes available to its users too. Contributions welcome: the whole point is that
it's small enough to understand, and made of parts old enough to trust.