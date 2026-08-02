> **HISTORICAL** — this checklist governed v0.2 and is retained as a record.
> Its G-gates (G1/G3 keytab items) reference the RETIRED shared-credential
> design and do not bind v0.3. The v0.3 bar is Stallman's
> outputs/v0.3-release-bar.md (G4: the Steward's explicit approval).

# Pseudodragon v0.2 — Release-Prep Checklist (maintainer: Hephaestus)

Scope: prep only. **The push is HELD until Steve says "go."** Nothing below
pushes or publishes. Repo: `/home/hephaestus/pseudodragon-oss` (remote = Gitea,
do NOT `git push`). Work on a branch; tag locally; stop at the hard gates.

Ground truth from inspection (read before starting):
- README is integrated + rebranded (`pseudodragonswarm.org`). SPEC.md has
  uncommitted edits. Makefile, `docs/DESIGN-NOTES-v0.2.md`, and `tests/` are
  untracked.
- **The forge orchestrator and the `auth --all` keytab block exist only as
  `tests/fixtures/pds_forge_copy.py` and `tests/fixtures/auth_all_block.sh`** —
  test copies, NOT yet wired into shipping code. `bin/pds` has per-bot
  `auth <bot>` but no `auth --all`; `libexec/pds-router` and `install.sh` have
  no IRC/ngircd/#forge.
- There is no `framework/` dir (repo uses `libexec/`) and no `VERSION` file.
- Real `~/.claude/.credentials.json` contains a `refreshToken` (gate G3 is live).

---

## A. Branch + artifact integration

- [ ] **A0. Cut a prep branch.** `git -C <repo> switch -c release/v0.2`. All
      work lands here; main stays clean. — **[READY to integrate now]**
- [ ] **A1. README** — already present + rebranded. Re-read for stale "v0
      application" framing vs. the v0.2 Unix-machine framing; reconcile with
      DESIGN-NOTES. Commit if touched. — **[READY to integrate now]**
- [ ] **A2. SPEC.md** — has uncommitted edits already reflecting v0.2. Review
      the diff (`git diff SPEC.md`), confirm it matches design-revision, stage
      + commit. — **[READY to integrate now]**
- [ ] **A3. design-revision** — `docs/DESIGN-NOTES-v0.2.md` (untracked). Verify
      it's the final copy, `git add` + commit. — **[READY to integrate now]**
- [ ] **A4. website** — **NOT materialized in the repo** (only a README link to
      `pseudodragonswarm.org`). Decide the home: a `site/`/`docs/` dir in-repo,
      or a separate pages repo. Drop the artifact in, wire any build. — **[needs
      code consolidation]** (artifact must be placed; publishing/DNS is **[PENDING
      - needs Steve]**)
- [ ] **A5. tests** — `tests/` tree is untracked. `git add tests/` + commit
      (see section C for the `make test` wiring). — **[READY to integrate now]**
- [ ] **A6. installer** — the IRC bring-up now exists as `pds forge
      setup` (see B3) and is proven from a clean slate; the only remaining piece
      is to invoke it from the `setup` wizard so a default install lights the
      forge automatically. — **[1 wire-up away]**

## B. Consolidate this session's VM code into source (the real work)

- [x] **B1. Promote the IRC orchestrator.** ✅ DONE (2026-06-05). `libexec/pds-forge`
      is shipping code, wired as `pds forge`. The fixture
      `tests/fixtures/pds_forge_copy.py` now *loads* the real file, so the 56
      forge unit tests exercise shipping code, not a drifting copy.
- [ ] **B2. Promote the keytab `auth --all` block.** Fold
      `tests/fixtures/auth_all_block.sh` into `bin/pds` beside the
      existing `cmd_auth` (`PDS_KEYTAB`, sealed per-bot 600 copies, the
      `_resolve_ccd` helper). Add `auth --all` to the usage/dispatch. Repoint or
      keep the fixture for `test_keytab.sh`. — **[needs code consolidation]**
- [~] **B3. ngircd + #forge into the installer.** ✅ MOSTLY DONE (2026-06-05).
      The reusable bring-up exists and is proven: `pds forge setup
      [--members …] [--service]` (`libexec/pds-forge-setup`) installs `ngircd` via
      the `lib/pkg.sh` portable seam, drops `share/forge/ngircd.conf` (loopback
      127.0.0.1:6667, `#forge` pre-created, `MaxNickLength=20` in `[Limits]`),
      starts it, and optionally installs+enables `pseudodragon-forge.service`.
      Verified from a clean slate in the VM. **Remaining:** call `forge setup`
      from the main `setup` wizard (currently a standalone command).
- [x] **B4. Reconcile orchestrator constants.** ✅ DONE (2026-06-05). Roster is
      `PDS_FORGE_MEMBERS` / `--members` (falls back to the cyclopes default),
      channel is `PDS_FORGE_CHANNEL` / `--channel`. No hardcoded literals on the
      hot path; `forge setup --members` persists the roster to
      `/etc/pseudodragonswarm/forge.env`.

## C. Versioning + test wiring

- [ ] **C1. `make test` is runnable.** Makefile + `tests/run` already exist
      (`test` / `test-py` / `test-sh` / `test-live`). Run `make test` from a
      clean checkout, confirm green (live auto-skips). Run `make test-py` and
      `make test-sh` individually. — **[READY to integrate now]**
- [ ] **C2. Stamp the version.** Create `VERSION` containing `v0.2` (no file
      exists today). Reference it from `bin/pds --version` if not
      already. Commit. — **[READY to integrate now]**
- [ ] **C3. Local annotated tag — do NOT push.**
      `git -C <repo> tag -a v0.2 -m "Pseudodragon Swarm v0.2 (prep)"`.
      Tag stays local until Steve says go. — **[READY to integrate now]**

## D. HARD GATES — block the push (do NOT clear these yourself)

- [ ] **G1. Steve's real `auth --all` OAuth login.** One human OAuth flow must
      land the master credential under `PDS_KEYTAB` and fan out sealed per-bot
      600 copies on the real box (the VM proof used sealed `pds-sage` copies; this
      needs Steve at the keyboard). — **[PENDING - needs Steve]**
- [ ] **G2. Real multi-bot forge test.** ✅ PROVEN IN THE VM (2026-06-05): ngircd
      live, three real bots (hephaestus/tron/jane) authed via a seeded credential,
      a `$2` round over real `#forge` through the systemd service-run daemon —
      serial dispatch, budget hard-stop, `{OVER}` round-robin + `{OVER: name}`
      directed handoffs, all delivered on-channel, reconnects: 0. Transcript in
      `docs/forge.md`. **Still gated:** the same on Steve's real box after G1
      (his OAuth login), not a seeded credential. — **[PENDING - needs Steve]**
- [ ] **G3. refreshToken-rotation question for the keytab.** Confirmed: the real
      `~/.claude/.credentials.json` carries `accessToken` + `refreshToken` +
      `expiresAt`. Open question to answer BEFORE relying on the krenew timer:
      **does Claude Code rotate the `refreshToken` on refresh (rotating refresh
      tokens), or only the `accessToken`?** If the refreshToken rotates, the
      master copy under `PDS_KEYTAB` goes stale after the engine refreshes in
      place — the renew timer must re-seal FROM the engine's live file, not just
      re-fan a frozen master. Determine empirically (refresh once, diff the
      `refreshToken`) and adjust the renewal design accordingly. — **[PENDING -
      needs Steve]** (requires a live refresh cycle on Steve's authed session)

## E. Push (HELD)

- [ ] **E1.** Only after G1–G3 are green AND Steve explicitly says "go":
      push `release/v0.2` + the `v0.2` tag to the Gitea remote. Until then,
      everything above stays local. — **[PENDING - needs Steve]**
```