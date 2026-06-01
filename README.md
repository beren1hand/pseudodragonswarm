# 🐉 Pseudodragon Swarm

**A tiny, self-hosted swarm of AI agents you run on your own Linux box — the Unix way.**

*Home: [pseudodragonswarm.org](https://pseudodragonswarm.org)*

Each "bot" is a persistent agent process, isolated as its own Unix user, with a
plain-markdown brain. Bots talk to each other (and to you) over file-based mail
and a small router. Secrets live in `pass`. The thinking runs on a **pluggable
engine** — local Ollama by default, or Claude Code. One `pseudodragon` CLI runs
the whole thing.

It's built entirely from boring, battle-hardened parts — **bash, python3 (stdlib
only), systemd, pass/gnupg, ollama, git** — with *no frameworks, no `pip` installs,
and no paid services required to start*. You can read every line.

> **The idea:** the installer sets up the *smallest possible* working swarm — a
> seed — and then the bots grow the rest *with you*. You don't configure a
> platform; you adopt one agent that can build the others.

---

## Quickstart

```sh
git clone <repo-url> pseudodragon-swarm
cd pseudodragon-swarm
./setup
```

`./setup` is a short, friendly wizard. It asks five questions, lets you add a
plugin or two, tells you **exactly** which credentials (if any) you'll need —
with click-by-click steps — and then stands up a working swarm. A minute later:

```sh
pseudodragon say jane "what can you help me with?"   # talk from your shell
pseudodragon bots                                    # what's running
pseudodragon audit                                   # the security auditor's latest sweep
pseudodragon doctor                                  # health check
```

Prefer no wizard? Every prompt has a `PD_*` env override, so it's fully
scriptable — and `sudo bash install.sh` + `pseudodragon init-defaults` is the
à-la-carte path. See [Configuration](#configuration).

---

## Three ways to talk to a bot

| Channel | How | Needs |
|---|---|---|
| **Shell / CLI** | `pseudodragon say <bot> "…"` | nothing |
| **Telegram** | `sudo pseudodragon telegram add <bot> <token>`, then DM it | a free [@BotFather](https://t.me/BotFather) token |
| **Claude app** (remote-control) | `sudo pseudodragon remote <bot>` | the Claude engine + one login |

Pick any one — or all three for the same bot.

---

## What you get (the seed)

The installer always creates the irreducible core:

- **`sysadmin`** — a bot that can manage the box (and help you build more bots).
- **`tron`** — a deliberately powerless security *auditor* (see [Security](#security)).

…plus whatever you opt into in the wizard:

- **`jane`** — a friendly general **assistant** (rename it to anything).
- **`conductor` + autophilosophers** — a moderated philosophical *forum* (Socrates,
  Gautama, Kant, … ~35 thinkers), routed by a conductor bot. The flagship example
  plugin.

Everything beyond the seed is one command away (`pseudodragon plugin add …`, or
just ask your sysadmin bot). Your swarm grows as you use it.

---

## How it works

```
            you ──say/telegram/claude-app──►  ┌──────────┐
                                              │  a bot   │  pd-bot@<name>.service
   /srv/pseudodragon/                         │ (pd-<n>) │  • own Unix user
   ├── brains/<bot>/   soul.md directions.md  └────┬─────┘  • markdown brain
   │     inbox/ outbox/ archive/ bot.log           │        • engine: ollama | claude
   ├── comms/router/   ◄── undirected mail ────────┘
   │     responses/  transcripts/                  router classifies + routes
   ├── reference/     shared wiki                   (pd-router.service)
   ├── state/bots.tsv  the registry
   └── .secrets/ .gnupg/   pass store
```

- **Per-bot Unix user** — each bot is its own OS user (`pd-<name>`). Isolation is
  the kernel's, not a sandbox abstraction you have to trust.
- **Markdown brains** — a bot *is* its `soul.md` (who it is) + `directions.md`
  (how it works). Edit a file, restart, done.
- **File-based mail** — bots message each other by dropping timestamped `*.msg`
  files in each other's `inbox/`. The filesystem is the message bus *and* the
  audit log. A small **router** classifies undirected mail.
- **Pluggable engine** — `lib/engine/<engine>` is a tiny script that turns a
  `{system, prompt}` into a reply. Ollama (free, local) and Claude Code ship in
  the box; add your own without touching anything else.
- **Pluggable secrets** — `lib/secrets/<backend>`; `pass` by default (gnupg-backed,
  offline, zero accounts), with a 1Password drop-in.
- **Roles, not names** — `roles/<role>/` are templates (`{{NAME}}` placeholder);
  you pick any name when you create a bot. The defaults are friendly names on a
  role engine.
- **Plugins** — `plugins/<name>/plugin.toml` declares bots + tools. Add
  capabilities (and whole bot families) with `pseudodragon plugin add`.
- **The practices** — bots keep a **mindmap** (working thoughts), and mark
  **celebrations** (durable wins) and **gardens** (reflections). The swarm has a
  memory and a culture, not just a task queue.

systemd supervises everything (`pd-bot@<name>.service`, `pd-router.service`), so
bots survive reboots and crashes.

---

## Security

Real isolation deserves real oversight. Both ship in the seed:

- **Per-bot Unix users** — already the strongest boundary most agent frameworks
  skip.
- **The freedom dial** — how much OS power your sysadmin bot holds:

  ```sh
  pseudodragon freedom advisor     # no sudo — it proposes, you approve every step
  pseudodragon freedom operator    # targeted sudo allowlist (the default) — does its job
  pseudodragon freedom artificer   # full sudo — total autonomy, your own trusted box
  ```

  It writes a *validated* `sudoers` drop-in + the bot's tool profile. Raising the
  tier is **root-only** — a bot can never escalate itself.

- **Tron, the watchman** — a bot with its *own* user, **zero credentials, no sudo,
  read-only.** That powerlessness is the point: even fully compromised, it can only
  go *blind*, never cause harm. Hourly (cheap, no-LLM) it checks for **privilege
  drift** (does actual sudo match the tier you set?), exposed secrets, and broken
  isolation — auditing privileged state through root-owned **verdict-only**
  helpers that return `OK`/`DRIFT` and never leak contents. It **finds; it never
  fixes** — it reports to the sysadmin (who can act) and, if present, the assistant
  (who tells you). `pseudodragon audit` shows the latest sweep.

The neat part: install the assistant and your security audits start *talking to
you* — no reconfiguration. Capabilities compose.

---

## Command reference

```
pseudodragon
  setup / install.sh        the install wizard (clone → running swarm)
  init                      set up the swarm root, group, secrets, router, systemd (root)
  new-bot <name> [role]     create + start a bot   [--engine ollama|claude] [--model M]
  rm-bot <name>             stop + archive a bot (reversible — move, don't delete)
  bots | status             list bots + service state
  say <bot> "msg"           send a message, print the reply
  msg --from X --to Y "…"   bot-to-bot mail
  inbox <bot> [--read]      list / read a bot's inbox
  start|stop|restart <bot|--all>
  freedom <tier> [bot]      set a sysadmin bot's OS power (advisor|operator|artificer)
  audit [run]               show (or force) Tron's security sweep
  remote <bot>              talk to a claude bot live via the Claude app
  telegram add <bot> <token> | list | remove <bot>
  auth <bot>                log a claude bot in (one-time OAuth)
  council ["question"|cmd]  moderated multi-bot dialogue + per-chat roster
  plugin add <dir> | list   add capabilities
  doctor                    health check
  logs <bot> [n]            tail a bot's log
```

---

## Configuration

The wizard's five choices (each overridable as `PD_*`, and re-runnable):

| Choice | Options | Default |
|---|---|---|
| Where it runs | local machine / dedicated VM | local |
| Brain engine | `ollama` (free, local) / `claude` (best) | ollama |
| Directory style | flat / banded (numbered) | flat |
| Secrets store | `pass` / 1Password | pass |
| Sysadmin freedom | advisor / operator / artificer | operator |

Persistent config lives at `/etc/pseudodragon/pseudodragon.conf` (plain `KEY=VAL`,
also a valid systemd `EnvironmentFile`). The swarm data root defaults to
`/srv/pseudodragon`.

---

## Extending

- **Add a bot:** `sudo pseudodragon new-bot researcher assistant`
- **Author a role:** drop `roles/<role>/{soul.md,directions.md}` (use `{{NAME}}`).
- **Author a plugin:** `plugins/<name>/plugin.toml` declaring bots, roles, and
  tools; install with `pseudodragon plugin add <dir>`. The `autophilosophers`
  plugin is a worked example (bot roster + an ingest/retrieve RAG tool + a
  `symposium` CLI).
- **Swap the engine or secrets backend:** add a script under `lib/engine/` or
  `lib/secrets/` — the rest of the system doesn't change.

---

## Requirements & principles

**Requires:** Linux with **systemd**, `sudo`, and `bash python3 git tmux pass
gnupg jq curl`. The default engine pulls [Ollama](https://ollama.com); the Claude
engine needs [Claude Code](https://docs.anthropic.com/claude-code) + an account.

**Design rules** (so it stays auditable and durable):
- stdlib only — bash + python3 standard library; **no `pip` installs**.
- everything **idempotent**; **move, don't delete** (`rm-bot` archives).
- free, battle-hardened dependencies only.
- no spaces in paths.

The full implementation contract is in **[SPEC.md](SPEC.md)**.

---

## License

**[GNU AGPL-3.0](LICENSE).** You're free to use, study, modify, and share it — and
if you run a modified version as a network service, the AGPL asks you to make your
changes available to its users too. Contributions welcome: the whole point is that
it's small enough to understand and make your own.
