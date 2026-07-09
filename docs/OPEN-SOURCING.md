# Open-sourcing this repo — the boundary and the knobs

What ships, what stays home, and where a new site puts its own values.
Maintained by the oss steward; the secrets sweep behind it covered the full
git history (218 commits, every blob — no credentials have ever been
committed; keep it that way: real values go in `/etc/pseudodragonswarm/`,
never in source).

## The split

- **Core (ships):** `bin/`, `lib/` (engine adapters, secrets backends,
  convo), `libexec/` (mail, registry, nexus, forge, corpus, health, voice),
  `setup`, `install.sh`, `systemd/`, `share/`, `roles/`, `tests/`, `docs/`.
- **Example site plugins (ship as examples, not defaults):**
  `plugins/household/` — one family's chores/inventory/kitchen automation;
  copy the shape, replace the contents. `plugins/autophilosophers/` — the
  GPP pattern.
- **Stays home:** `docs/history/` (the operator's own letters; excluded from
  release tarballs via `.gitattributes export-ignore`). All real site values
  — usernames, tailnet IPs, vault refs, dashboard URLs — live in
  `/etc/pseudodragonswarm/pds.conf` and unit env files, which are never in
  this repo.

## Site knobs (set at install; the code has no personal defaults)

| Where | Key | Meaning |
|---|---|---|
| pds.conf | `HUMAN=` | the human account (`pds share` grantee) |
| pds.conf | `AUTHORIZED=` | IRC nicks allowed to dispatch (bridges fail closed) |
| pds.conf | `TELEGRAM_ROUTER_TOKEN_REF=` | op:// ref of the router vault token (required for Telegram) |
| env | `PDS_GMAIL_REDIRECT_URI` | your dashboard's `/gmail/callback` (web OAuth flow) |
| env | `PDS_WORKER_IP` | tailnet address the worker ircd listens on |
| env | `PD_VOICE_SOCKET`, `PD_CUE` | voice sidecar plumbing |
| env | `GMAIL_MCP_DIR`, `PDS_DASH_INGEST_ENV` | gmail/dashboard file locations |
| env | `PDS_ENGINEER_BOT`, `PDS_OPERATOR_BOT` | wake-failure alert recipients |
| env | `PDS_SWEEP_BOT`, `PDS_SWEEP_FIXER_BOT`, `PDS_SWEEP_BRAIN` | health-sweep identities |
| env | `OP_TOKEN_FILE` | 1Password service-account token file (else: first readable sysadmin token) |
| unit drop-in | `User=` on `pds-nexus-web` | the human's own login (their reader) |

Defaults that remain in source are the *shipped example party* (hephaestus,
tron, jane, conductor, the cyclopes) — role names any install may keep or
rename; none is a real person.

## Before any public push

1. `make test` green (modulo environment skips).
2. Sweep the diff since the last sweep for secrets and personal context —
   the oss steward's job; ask before pushing.
3. The license is AGPLv3 and stays AGPLv3.
