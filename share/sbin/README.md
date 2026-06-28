# Scoped cross-user wrappers (`/usr/local/sbin`)

Root-owned, read-only stand-ins that let the low-privilege **nexus** user reach a
bot's Claude session output **without** any broad file-read grant on the bot's
owner-only `.claude/` subtree (`drwx--S---`). Each is invoked *as the owning bot*
via a narrow sudoers grant, and self-defends with a realpath gate + an ownership
check (`-O`), so a planted symlink resolves either outside `brains/` (gate) or to
a file the caller doesn't own (refused).

| wrapper | purpose |
|---|---|
| `pds-tail-session <jsonl> <N>` | `tail -c +N` of one session jsonl the caller owns (read reply text) |
| `pds-ls-sessions <projects-dir>` | list the caller's own `*.jsonl` as `<mtime> <size> <path>` (find which session is current) |

`pds-nexus-voice` needs **both**: `pds-ls-sessions` to SCAN for the live session
file and its size, `pds-tail-session` to READ new bytes. Scanning the dir directly
as nexus hits `EACCES` (the bug that hung every voice turn — the capture was never
fed, so the sidecar said "<bot> is taking too long" though the bot had answered).

## Install (not yet wired into `pds deploy` / `setup` — do by hand)

```sh
sudo install -o root -g root -m 0755 share/sbin/pds-tail-session /usr/local/sbin/
sudo install -o root -g root -m 0755 share/sbin/pds-ls-sessions  /usr/local/sbin/
```

Grant per voice bot (one line per `(bot)`), validated with `visudo -c`:

```
nexus ALL=(jane) NOPASSWD: /usr/bin/tmux, /usr/local/sbin/pds-tail-session, /usr/local/sbin/pds-ls-sessions
```

→ `/etc/sudoers.d/pds-nexus-voice`, mode `0440`. The `tmux` grant is the inject
path; the two wrappers are the capture path.

TODO: fold this install + the sudoers drop-in into `setup`/`pds deploy` so a fresh
host reproduces the voice capture path automatically.
