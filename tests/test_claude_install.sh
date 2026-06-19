#!/usr/bin/env bash
# test_claude_install.sh — pds_ensure_claude_install gives a fresh claude bot its OWN
# self-updating install at ~/.local/bin/claude.
#
# THE BUG (2026-06-18): neither new-bot nor auth installed the per-user claude, so every
# freshly-created claude bot ran off the root-owned /usr/local/bin/claude and `claude`
# /doctor nagged "claude command at ~/.local/bin/claude missing or broken" on every launch
# (and the bot could not self-update). Fix: a shared, idempotent pds_ensure_claude_install
# called by BOTH new-bot and auth.
#
# Pure-logic, no root, no network: stubs `sudo` (passthrough) and `claude` (fake installer).
set -uo pipefail
SHTEST_NAME="claude_install"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/pds-claudeinstall.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

export PDS_CONF="$TMP/pds.conf"
export SWARM_ROOT="$TMP/srv"
export USER_PREFIX=""
mkdir -p "$SWARM_ROOT/state"
# shellcheck source=/dev/null
. "$REPO/lib/pdlib.sh"; pds_load_config

# Stubs: a passthrough `sudo` (drops "-u <user>" so we run as the test user) and a fake
# `claude` whose `install` subcommand creates ~/.local/bin/claude under $HOME, like the real one.
mkdir -p "$TMP/bin"
cat > "$TMP/bin/sudo" <<'EOF'
#!/usr/bin/env bash
[ "$1" = "-u" ] && shift 2
exec "$@"
EOF
cat > "$TMP/bin/claude" <<'EOF'
#!/usr/bin/env bash
if [ "${1:-}" = install ]; then mkdir -p "$HOME/.local/bin"; : > "$HOME/.local/bin/claude"; fi
exit 0
EOF
chmod +x "$TMP/bin/sudo" "$TMP/bin/claude"
export PATH="$TMP/bin:$PATH"

# 1. the function exists (the single point both new-bot and auth call)
check "pds_ensure_claude_install is defined" declare -F pds_ensure_claude_install

# 2. fresh bot with no local install -> installs it
H1="$TMP/bot1"; mkdir -p "$H1"
pds_ensure_claude_install "bot1" "$H1" "$H1/.claude" >/dev/null 2>&1
check "creates ~/.local/bin/claude for a fresh bot" test -e "$H1/.local/bin/claude"

# 3. idempotent: a bot that already has it is left untouched (no re-install)
H2="$TMP/bot2"; mkdir -p "$H2/.local/bin"; printf 'PREEXISTING' > "$H2/.local/bin/claude"
pds_ensure_claude_install "bot2" "$H2" "$H2/.claude" >/dev/null 2>&1
assert_eq "idempotent — leaves an existing install alone" "PREEXISTING" "$(cat "$H2/.local/bin/claude")"

# 4. non-fatal + no-op when no bootstrap claude is on PATH (offline / un-provisioned host)
H3="$TMP/bot3"; mkdir -p "$H3"
( PATH="/nonexistent"; pds_ensure_claude_install "bot3" "$H3" "$H3/.claude" ) >/dev/null 2>&1; rc=$?
assert_eq "returns 0 (non-fatal) with no bootstrap claude" "0" "$rc"
check "skips install when no bootstrap claude exists" test ! -e "$H3/.local/bin/claude"

# 5. guards empty args (a malformed caller never errors out)
check "no-ops cleanly on empty user/home" pds_ensure_claude_install "" ""

# 6. both call sites are wired up in bin/pds (regression guard: don't silently drop the call)
assert_eq "wired into both new-bot and auth" "2" "$(grep -c 'pds_ensure_claude_install' "$REPO/bin/pds")"

finish
