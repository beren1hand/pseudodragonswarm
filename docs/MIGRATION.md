# Dogfooding migration — Lair → VM → clean Lair → back

**Status:** planned (2026-06-04). **Owner:** Hephaestus. **Governs:** moving the
live "Lair" swarm onto the OSS framework without losing data.

The goal is to **dogfood the OSS framework as the real swarm**, not a toy. The VM
is the staging ground and the safety net: we build the framework swarm in a VM,
pour the Lair's data into it, prove it works, then rebuild the Lair host on the
framework and pour the validated data back. The VM stays as a rollback for a
while after.

Reversibility is the rule at every step: **move, don't delete; snapshot before
each phase; nothing irreversible without Steve.** (See `share/CLAUDE.md` →
Security.)

---

## Topology

- **Lair (current):** bespoke tree under `~/pseudodragon_swarm/` — numbered bands,
  per-bot brains under `00 Brains/`, shared wiki under `20 Reference/swarm/`, RAG
  indexes under `50 Databases/`, host services (Caddy, voice sidecar, Ollama, ZFS
  pools). Bots run mostly as one Unix user today.
- **Framework (target):** FHS layout — `/var/lib/pseudodragonswarm/{brains,comms,reference,
  state}`, one Unix user per bot, shared scaffold at `/opt/pseudodragonswarm/share/
  CLAUDE.md`, framework at `/opt/pseudodragonswarm`. Driven by `pseudodragonswarm`.
- **VM (staging):** a named libvirt VM (`pds vm create <name>`) running
  the framework install — the rehearsal + backup before we touch the Lair host.

---

## Phase 0 — Freeze + back up (gate everything on this)

- [ ] 3-2-1 is green first: Pool_4T mirror dir + Gitea remotes current; restic
      off-site if available. **Do not start without a restorable copy.**
- [ ] Inventory what must survive: bot brains (`soul.md`/`directions.md`/mindmap
      mindmaps), the shared wiki, RAG indexes + their source corpora, comms history,
      native-memory dirs, host-service configs (Caddy, voice, systemd, ZFS).
- [ ] Snapshot the Lair (ZFS snapshot of the relevant datasets).
- [ ] Note the **host-specific** pieces the framework install does NOT yet manage,
      so they're re-wired by hand later: voice sidecar, Caddy + internal CA, ZFS
      pool imports, Ollama model cache, Tailscale, the `~/bin` dashboards.

## Phase 1 — Stand up the framework swarm in a fresh VM

- [ ] `pds vm create lairstage` (or run `./setup`, target = VM, name it).
- [ ] In the VM: install framework, engine = claude, `init-defaults`
      (sysadmin bot is **hephaestus**), then `auth --all`.
- [ ] Confirm: `pds doctor` green; a bot answers `pds say
      hephaestus "hello"`; the shared scaffold is at `/opt/pseudodragonswarm/share/
      CLAUDE.md`; each bot home has `CLAUDE.md` (with the scaffold `@import`) +
      `mindmap/`.

## Phase 2 — Migrate Lair data → VM (map old bands → FHS)

rsync, preserving content; **map paths, don't dump the old tree in raw:**

| Lair (band)                                   | Framework (FHS)                                  |
|-----------------------------------------------|--------------------------------------------------|
| `00 Brains/<bot>/{soul,directions}.md`        | `/var/lib/pseudodragonswarm/brains/<bot>/` (canon)        |
| `00 Brains/<bot>/00 MindMap/`                 | `/var/lib/pseudodragonswarm/brains/<bot>/mindmap/`     |
| `20 Reference/swarm/`                         | `/var/lib/pseudodragonswarm/reference/`                   |
| `50 Databases/.../rag-indexes/`               | per-bot RAG index dir + `retrieve` hook          |
| comms / bot-mail history                      | `/var/lib/pseudodragonswarm/comms/` + per-bot `archive/`  |
| native-memory dirs (`~/.claude/.../memory`)   | each bot user's `~/.claude/.../memory`           |

- [ ] For each migrated bot: re-stamp `CLAUDE.md` if absent (the framework's
      `new-bot` does this), rename `00 MindMap` → `mindmap` (+ celebrations/, garden/), re-apply the
      least-privilege perms (brain not group-writable; inbox `2770`).
- [ ] Re-point each RAG bot's `retrieve` hook at its moved index.

## Phase 3 — Validate in the VM

- [ ] Every bot starts headless and answers; remote-control reaches a bot.
- [ ] Mindmaps present + readable; RAG retrieval returns grounded context.
- [ ] Bot-mail flows end to end; Tron sweep runs.
- [ ] Injection spot-check: a hostile inbox message does **not** change behavior;
      one bot cannot write another bot's `CLAUDE.md`/canon.
- [ ] Snapshot the VM as `migrated` (this is the copy we pour back).

## Phase 4 — Clean the Lair host

- [ ] Final fresh backup of the Lair (restic + Pool_4T), independent of Phase 0.
- [ ] **Archive, don't delete**, the bespoke tree: move `~/pseudodragon_swarm/`
      aside (e.g. to Pool_4T) so it's restorable for weeks.
- [ ] Lay down the framework natively on the host: `pseudodragonswarm` install →
      `/opt/pseudodragonswarm`, `/var/lib/pseudodragonswarm`, `/opt/pseudodragonswarm/share`.
- [ ] Re-wire the host-specific pieces noted in Phase 0 (voice, Caddy, ZFS,
      Ollama cache, dashboards). These live outside the framework for now.

## Phase 5 — Pour the validated data back, VM → Lair

- [ ] rsync the `migrated` VM's `/var/lib/pseudodragonswarm/` (brains incl. mindmaps,
      reference, comms) onto the cleaned Lair host.
- [ ] Re-auth (`auth --all` + codex device-auth); re-point voice/router at the
      live bots; re-apply per-bot permission profiles.
- [ ] Full validation again (Phase 3 list) on the real host.

## Phase 6 — Settle

- [ ] Keep the VM `migrated` snapshot as a rollback for ≥1 week.
- [ ] Once the native Lair has survived several days + reboots, decommission the
      VM and fold any lessons back into the installer / this doc.

---

## Per-bot live cutover (the additive path we actually used)

The phased plan above moves the *whole* swarm at once. In practice we migrated
bots **one at a time, additively** — the v2 layout lives alongside the running
v1 swarm, and each bot cuts over without disturbing the others. Lower-risk, and
the path proven on the cyclopses (brontes/steropes/arges) and Jane, 2026-06-13.

**Runbook (one bot):**
1. `/compact` the bot's live session **first**, then stop its v1 service/tmux.
   (A long transcript can overflow Opus 4.8's 200K window on a fresh
   `--continue`, and you can't `/compact` out of a wedged over-limit resume.)
2. `pds new-bot <name> <role> --import <old-brain> --model claude-opus-4-8
   --no-start`. The `--model` is **not** optional — without a pin the bot falls
   back to the account default, which may be a **gated/unavailable** model (e.g.
   Fable 5). `--import` overlays the bot's real soul/directions/mind over the
   role scaffold but **excludes `.claude/`**, so the freshly-seeded permission
   profile (the allow-list) survives.
3. Re-home the transcript: **copy** the old session `*.jsonl` into the new
   encoded-cwd dir
   (`…/brains/<name>/.claude/projects/-var-lib-pseudodragonswarm-brains-<name>/`).
   `claude --continue` then resumes the exact session. Copy, never move — the old
   brain is the rollback.
4. Join the keytab (`pds auth --all`), then
   `systemctl enable --now pds-remote@<name>.service`.

**Gotchas (most already baked into the code; listed so they aren't re-learned):**
- **Model pin** — see step 2. Code: `pds-remote-run` passes `--model
  $CLAUDE_MODEL`; set `CLAUDE_MODEL` in `pds.conf`.
- **nologin + tmux** — bot users have `nologin`; the service sets
  `SHELL=/bin/bash` so tmux can launch their command (`pds-remote@.service`).
- **claude on PATH** — `install.sh` relocates the CLI to `/usr/local/bin` so
  every bot uid can exec it.
- **bypass consent** — `pds-seed-claude-onboarding` pre-accepts the one-time
  prompts so headless launch doesn't stall.
- **Don't hand-copy the old `settings.json`.** To preserve a bot's
  model/statusLine, **merge** those keys into the *seeded* settings.json — do not
  overwrite it, or you drop the allow-list. A non-sysadmin bot runs in **default**
  permission mode (only sysadmins get `--dangerously-skip-permissions`); with no
  allow-list, every tool call pops a TUI prompt that **nobody can answer
  headlessly (voice/Telegram)** → silent stall. This is what bit Jane: her v1
  allow-list lived in `settings.local.json`, which the import dropped.
- **claude.ai connectors are account-side.** Gmail/Calendar/Todoist follow the
  *account* (same `accountUuid`), not local `.mcp.json` — they resolve
  automatically once the bot is on the keytab. But the allow-list must still name
  them (`mcp__claude_ai_Gmail`, … — server-level grants work; a `deny` entry
  overrides for irreversible ops like `delete_event`/`delete-object`).

**Port-pending (the router/voice stack is not in OSS yet).** When it lands, two
live-swarm lessons must come with it:
- Repointing a voiced bot = registry `tmux_socket` + `project_dir`, restart the
  router, and reset its `<bot>-jsonl-pos` to **EOF** of the new jsonl (the
  router's `load_jsonl_pos` keys on the byte offset, not the filename, so a stale
  offset replays old output as if fresh).
- The scoped jsonl reader (`pds-tail-session`) must accept the bot's **brain**
  path (`…/brains/<me>/.claude/projects/*/*.jsonl`), **not** a hardcoded
  `/home/<me>`. v2 bots run with `HOME` pointed at the brain while their passwd
  home may still be `/home/<me>` (e.g. a shared uid like jane+poppins, where you
  can't `usermod -d` until the sharer moves off). Key the match on `$me` and
  allow both roots.

---

## Risks / watch-items

- **PATH shadow on the Lair:** the framework drops `/usr/local/bin/pseudodragonswarm`,
  which can shadow Steve's `~/bin` dashboard of the same name. Decide a rename or
  precedence before Phase 4.
- **Per-user split:** the Lair runs bots largely as one user today; the framework
  is one-user-per-bot. Phase 2 must create the users and re-own each brain — the
  `drwxr-s---` ownership trap bites when re-owning across users.
- **What the installer doesn't cover yet:** voice, reverse proxy + CA, ZFS, model
  cache. Treat these as manual host setup, tracked separately, until the framework
  grows host-service plugins.
- **Native-memory portability:** the memory dir is keyed by an encoded project
  path; moving a brain changes the encoding. Migrate each bot user's `~/.claude`
  as the engine's own state, and verify recall after the move.
