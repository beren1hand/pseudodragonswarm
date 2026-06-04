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
  test copies, NOT yet wired into shipping code. `bin/pseudodragon` has per-bot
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
- [ ] **A6. installer** — `install.sh`/`setup` exist but have **no ngircd /
      #forge** step yet; integrate the installer artifact + the new IRC bring-up
      (see B3). — **[needs code consolidation]**

## B. Consolidate this session's VM code into source (the real work)

- [ ] **B1. Promote the IRC orchestrator.** Move `tests/fixtures/pds_forge_copy.py`
      out of fixtures into shipping code as `libexec/pds-forge` (the repo's
      convention is `libexec/`, not a `framework/` dir). Wire it as a
      `pseudodragon forge` subcommand in `bin/pseudodragon` (or its own launcher).
      Keep the fixture as the test's frozen copy, or repoint the test at the real
      file. — **[needs code consolidation]**
- [ ] **B2. Promote the keytab `auth --all` block.** Fold
      `tests/fixtures/auth_all_block.sh` into `bin/pseudodragon` beside the
      existing `cmd_auth` (`PDS_KEYTAB`, sealed per-bot 600 copies, the
      `_resolve_ccd` helper). Add `auth --all` to the usage/dispatch. Repoint or
      keep the fixture for `test_keytab.sh`. — **[needs code consolidation]**
- [ ] **B3. ngircd + #forge into the installer.** Add to `install.sh`/`setup`:
      install `ngircd`, drop a minimal local-only config (127.0.0.1:6667), ensure
      `#forge` exists/is joinable, enable the service. No TLS/no external bind —
      localhost only. — **[needs code consolidation]**
- [ ] **B4. Reconcile orchestrator constants.** `pds_forge_copy.py` hardcodes
      `CYCLOPES=["arges","brontes","steropes"]` and `#forge`. Make the roster +
      channel config-driven (roles registry), not literals, before it ships as a
      generic citizen-of-the-machine. — **[needs code consolidation]**

## C. Versioning + test wiring

- [ ] **C1. `make test` is runnable.** Makefile + `tests/run` already exist
      (`test` / `test-py` / `test-sh` / `test-live`). Run `make test` from a
      clean checkout, confirm green (live auto-skips). Run `make test-py` and
      `make test-sh` individually. — **[READY to integrate now]**
- [ ] **C2. Stamp the version.** Create `VERSION` containing `v0.2` (no file
      exists today). Reference it from `bin/pseudodragon --version` if not
      already. Commit. — **[READY to integrate now]**
- [ ] **C3. Local annotated tag — do NOT push.**
      `git -C <repo> tag -a v0.2 -m "Pseudodragon Swarm v0.2 (prep)"`.
      Tag stays local until Steve says go. — **[READY to integrate now]**

## D. HARD GATES — block the push (do NOT clear these yourself)

- [ ] **G1. Steve's real `auth --all` OAuth login.** One human OAuth flow must
      land the master credential under `PDS_KEYTAB` and fan out sealed per-bot
      600 copies on the real box (the VM proof used sealed `pds-sage` copies; this
      needs Steve at the keyboard). — **[PENDING - needs Steve]**
- [ ] **G2. Real multi-bot forge test.** With ngircd live and ≥2 real bots
      authed via the keytab, run a `#forge` conversation through `pds-forge`:
      serial dispatch, `$N` budget hard-stop, `{OVER}` (bare round-robin +
      `{OVER: name}` directed) all verified on the real machine, not the VM. —
      **[PENDING - needs Steve]** (needs G1 first)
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