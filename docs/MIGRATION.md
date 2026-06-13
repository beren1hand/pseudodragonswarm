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
- [ ] Inventory what must survive: bot brains (`soul.md`/`directions.md`/mind
      palaces), the shared wiki, RAG indexes + their source corpora, comms history,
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
      `mind/`.

## Phase 2 — Migrate Lair data → VM (map old bands → FHS)

rsync, preserving content; **map paths, don't dump the old tree in raw:**

| Lair (band)                                   | Framework (FHS)                                  |
|-----------------------------------------------|--------------------------------------------------|
| `00 Brains/<bot>/{soul,directions}.md`        | `/var/lib/pseudodragonswarm/brains/<bot>/` (canon)        |
| `00 Brains/<bot>/00 MindMap/`                 | `/var/lib/pseudodragonswarm/brains/<bot>/mind/`     |
| `20 Reference/swarm/`                         | `/var/lib/pseudodragonswarm/reference/`                   |
| `50 Databases/.../rag-indexes/`               | per-bot RAG index dir + `retrieve` hook          |
| comms / bot-mail history                      | `/var/lib/pseudodragonswarm/comms/` + per-bot `archive/`  |
| native-memory dirs (`~/.claude/.../memory`)   | each bot user's `~/.claude/.../memory`           |

- [ ] For each migrated bot: re-stamp `CLAUDE.md` if absent (the framework's
      `new-bot` does this), rename `00 MindMap` → `mind`, re-apply the
      least-privilege perms (brain not group-writable; inbox `2770`).
- [ ] Re-point each RAG bot's `retrieve` hook at its moved index.

## Phase 3 — Validate in the VM

- [ ] Every bot starts headless and answers; remote-control reaches a bot.
- [ ] Mind palaces present + readable; RAG retrieval returns grounded context.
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

- [ ] rsync the `migrated` VM's `/var/lib/pseudodragonswarm/` (brains incl. palaces,
      reference, comms) onto the cleaned Lair host.
- [ ] Re-auth (`auth --all` + codex device-auth); re-point voice/router at the
      live bots; re-apply per-bot permission profiles.
- [ ] Full validation again (Phase 3 list) on the real host.

## Phase 6 — Settle

- [ ] Keep the VM `migrated` snapshot as a rollback for ≥1 week.
- [ ] Once the native Lair has survived several days + reboots, decommission the
      VM and fold any lessons back into the installer / this doc.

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
