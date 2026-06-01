# Pseudodragon Swarm — implementation spec (v0, basic/free/battle-hardened)

A multi-bot "swarm" of persistent agent processes, isolated per Unix user,
organized by a banded filesystem, talking over file-based mail + a router,
secrets in `pass`, brains powered by a pluggable engine (Ollama in the VM,
Claude Code in production). One `pseudodragon` CLI ties it together.

**Hard rules:** stdlib only (bash + python3 stdlib), no pip installs. No spaces
in paths. Everything idempotent. Move-don't-delete. Free + battle-hardened deps
only: bash, python3, systemd, pass/gnupg, ollama, git, jq, coreutils.

## Install layout (the framework — read-only, root-owned)
```
/opt/pseudodragon/
  bin/pseudodragon           # the CLI (bash)
  lib/pdlib.sh               # shared bash library (the contract hub)
  lib/engine/ollama          # _engine_generate impl (reads stdin JSON, writes reply)
  lib/engine/claude          # production engine (documented stub)
  lib/secrets/pass           # _secret_get/_secret_set impl
  lib/secrets/onepassword    # stub
  libexec/pd-bot-run         # the per-bot agent loop (python3)
  libexec/pd-router          # the router daemon (python3)
  systemd/pd-bot@.service
  systemd/pd-router.service
  roles/<role>/{soul.md,directions.md}
  plugins/<plugin>/...
```
`/usr/local/bin/pseudodragon` -> `/opt/pseudodragon/bin/pseudodragon`.

## Config: `/etc/pseudodragon/pseudodragon.conf` (KEY=VAL; also a valid systemd EnvironmentFile)
```
SWARM_ROOT=/srv/pseudodragon
GROUP=pseudodragon
USER_PREFIX=pd-
ENGINE=ollama
OLLAMA_HOST=http://127.0.0.1:11434
OLLAMA_MODEL=llama3.2:1b
SECRETS_BACKEND=pass
PASSWORD_STORE_DIR=/srv/pseudodragon/.secrets
GNUPGHOME=/srv/pseudodragon/.gnupg
POLL_INTERVAL=2
```

## Swarm data root (`$SWARM_ROOT`, group `$GROUP`, setgid 2775)
```
brains/<bot>/
   soul.md directions.md identity.md       # identity.md generated at new-bot
   inbox/  outbox/  archive/  bot.log
comms/
   router/inbox/        # undirected mail the router classifies
   responses/           # <id>.reply  (replies to `say`/CLI senders)
   transcripts/         # thread logs, e.g. symposium-<id>.md
reference/README.md  # shared wiki seed
state/bots.tsv       # registry: name<TAB>role<TAB>user<TAB>plugin
.secrets/  .gnupg/      # pass store + its gpg home
```
Bands are extensible (full scheme adds utilities, code,…); v0 uses the above.

## Message file (`*.msg`) — written into a bot's `inbox/` (or `comms/router/inbox/`)
Filename: `<unixepoch>-<6hex>__from-<sender>.msg` (lexically sortable = chronological).
```
from: <sender>           # bot name, "cli", or "router"
to: <recipient>          # bot name, "router", or "swarm"
subject: <text>
thread: <thread-id|empty>
reply_to: <none|bot-name|cli:<id>|transcript:<relpath>>
date: <iso8601>
---
<body>
```

## `lib/pdlib.sh` — sourced by the CLI + tools. Required functions:
- `pd_load_config` — source the conf; export all keys; set defaults if unset.
- `pd_is_root` / `pd_need_root`
- `pd_user <bot>`  -> echoes `${USER_PREFIX}${bot}`
- `pd_brain <bot>` -> echoes `$SWARM_ROOT/brains/<bot>`
- `pd_msg_write <from> <to> <subject> <reply_to> <thread> <body>` — atomically (tmp+mv)
  drop a well-formed `.msg` into `<to>`'s inbox; `<to>`=router|swarm -> router/inbox.
- `pd_register_bot <name> <role> <user> <plugin>` / `pd_bots` (cat registry, skip dup)
  / `pd_bot_role <name>`
- `secret_get <name>` / `secret_set <name> <value>` — source `lib/secrets/$SECRETS_BACKEND`
  and call `_secret_get`/`_secret_set`.
- `engine_generate <system_prompt_string> <user_message_string>` — source
  `lib/engine/$ENGINE` and call `_engine_generate` (system+user on stdin as JSON
  `{"system":..,"prompt":..}`, reply text on stdout). (Bash callers; the python
  loop talks to the engine itself — see below.)
- `pd_log <bot> <line>` -> append to `$brain/bot.log` with timestamp.

## Engines
`lib/engine/ollama`: reads JSON `{"system":..,"prompt":..}` on stdin, POSTs to
`$OLLAMA_HOST/api/generate` with `{model:$OLLAMA_MODEL, system, prompt, stream:false}`,
prints `.response` (parse with jq or python). `lib/engine/claude`: documented stub that
would `claude -p` under tmux in production.

**`libexec/pd-bot-run <bot>` may call Ollama directly** (python urllib) for ENGINE=ollama;
for other engines exec `/opt/pseudodragon/lib/engine/$ENGINE` (stdin JSON -> stdout reply).
Keeps the engine the only swappable brain seam.

## Secrets
`lib/secrets/pass`: `_secret_get <name>` = `PASSWORD_STORE_DIR=.. GNUPGHOME=.. pass show <name>`;
`_secret_set <name> <val>` = `... pass insert -m -f <name>`. `init` creates a no-passphrase
GPG key (batch), `pass init <keyid>`, store dir group-readable so pd-* bots can decrypt.

## `libexec/pd-bot-run <bot>` (python3 stdlib)
Load conf + brain (soul.md+directions.md+identity.md). Build SYSTEM prompt =
identity + soul + directions + 3-line operating preamble ("You are a bot in a
swarm; be concise; you got a message; reply plainly"). Loop every POLL_INTERVAL:
list `inbox/*.msg` oldest-first; for each: parse; USER prompt = "From {from}
(subject: {subject}):\n{body}"; get reply from engine; deliver by `reply_to`:
`cli:<id>`->write `comms/responses/<id>.reply`; bot-name->pd-mail back;
`transcript:<rel>`->append; else->`outbox/`. Always append to thread transcript +
bot.log. Then `mv` the .msg to `archive/`. Robust: one bad msg -> log + archive, never crash.

## `libexec/pd-router` (python3 stdlib, runs as pd-router)
Watch `comms/router/inbox/`. Per msg: if `to:` is a known bot -> deliver to its inbox.
If `to:` in {router,swarm,""} -> classify: scan body for a known bot name or role keyword;
else deliver to `conductor` if present, else `assistant`. Log every routing decision to
`comms/transcripts/router.log`. Deliver = atomic mv into target inbox.

## CLI `bin/pseudodragon <cmd>`
- `init` (root) — create group; SWARM_ROOT + bands (setgid, chgrp); write conf if absent;
  init secrets (gpg+pass); install systemd templates -> /etc/systemd/system + daemon-reload;
  create `pd-router` user + enable pd-router.service; seed reference/README; symlink CLI.
- `new-bot <name> [role=assistant]` (root) — create user `pd-<name>` (group $GROUP, home
  /home/pd-<name>); make brain from `roles/<role>` (substitute `{{NAME}}`->Name,
  `{{ROLE}}`->role); generate identity.md; chown brain to pd-<name>:$GROUP; register;
  `systemctl enable --now pd-bot@<name>`.
- `rm-bot <name>` — stop+disable service; mv brain to history (never hard-delete); keep user.
- `start|stop|restart|status [name|--all]` — sudo systemctl on pd-bot@<name> (+pd-router).
- `say <bot> "msg"` — pd_msg_write from=cli reply_to=cli:<id> to=<bot>; poll
  `comms/responses/<id>.reply` up to ~60s; print it.
- `msg --from X --to Y [--subject S] "body"` — bot-mail via pd_msg_write.
- `inbox <bot> [--read]` — list/print inbox.
- `bots` — registry + per-bot service `is-active`.
- `plugin add <dir>` — read `plugin.toml`; copy its `roles/*` into /opt/pseudodragon/roles;
  `new-bot` each declared bot; install `tools/*` -> /usr/local/bin. `plugin list`.
- `doctor` — verify group, dirs, conf, ollama reachable + model present, secrets round-trip,
  router active, each bot service state. Exit nonzero on any failure.
- `logs <bot>` — tail brain/bot.log.

## systemd
`pd-bot@.service`: `User=pd-%i`, `Group=pseudodragon`, `EnvironmentFile=/etc/pseudodragon/pseudodragon.conf`,
`ExecStart=/opt/pseudodragon/libexec/pd-bot-run %i`, `Restart=always`, `RestartSec=2`.
`pd-router.service`: `User=pd-router`, same EnvironmentFile, `ExecStart=.../pd-router`, `Restart=always`.

## Roles (defaults, zero external deps) — `roles/<role>/{soul.md,directions.md}`
`sysadmin` (builder/fixer w/ sudo lane), `sysassist` (read-only explainer/relay),
`conductor` (orchestrator persona on the router; decides multi-bot dispatch),
`assistant` (local-only daily helper: notes/todo, no external services).
Souls are LEAN (~150-250 words) — the engine is a 1B model. `{{NAME}}` placeholder for the name.

## Plugins — `plugins/<name>/plugin.toml`
```
name = "autophilosophers"
description = "..."
[bots]
socrates  = "socrates"     # value = role dir under this plugin's roles/
aristotle = "aristotle"
gautama   = "gautama"
[tools]
symposium = "tools/symposium"
```
`autophilosophers` ships `roles/{socrates,aristotle,gautama}` + `tools/symposium`:
`symposium "<question>"` posts the question to each philosopher in turn (each sees the
running thread), collects replies into `comms/transcripts/symposium-<id>.md`, prints it.
Demonstrates multi-bot orchestration with zero external deps.

## Definition of done (the goal)
`pseudodragon init` on a clean box; `doctor` green; the 4 default bots created, running,
and each replies to `pseudodragon say <bot> "hello"`; bot-to-bot mail delivers; the router
classifies an undirected message; a secret round-trips through `pass`; `plugin add
autophilosophers` then `symposium "<q>"` produces a real 3-voice dialogue. All on free,
local, battle-hardened parts.
