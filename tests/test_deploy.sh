#!/usr/bin/env bash
# test_deploy.sh — deploy must target the canonical prefix, never self-locate.
# The bug this guards: running `./bin/pds deploy` from the repo deployed the repo
# onto itself (PDS_PREFIX self-locates), repointed /usr/local/bin/pds at the repo,
# and left /opt stale — while printing ">> deployed".
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

if [ "$(id -u)" != 0 ]; then
  skip "deploy sandbox checks" "need root"
  finish; exit $?
fi

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/dst"

# Sandbox: PDS_DEPLOY_PREFIX overrides the canonical /opt target for tests only.
out="$(PDS_CONF=/dev/null SWARM_ROOT="$T" PDS_DEPLOY_PREFIX="$T/dst" "$REPO/bin/pds" deploy "$REPO" 2>&1)"
assert_contains "deploy announces the real target" "$out" "$T/dst"
check "deployed tree has bin/pds"                 test -f "$T/dst/bin/pds"
check "deployed tree has the mail courier"        test -f "$T/dst/libexec/pds-mail-courier"
check "deployed tree has no .git"                 bash -c "! test -e '$T/dst/.git'"

# Self-deploy refusal: src == dst must die, not silently no-op.
not_check "deploy refuses when source IS the target" \
  bash -c "PDS_CONF=/dev/null SWARM_ROOT='$T' PDS_DEPLOY_PREFIX='$REPO' '$REPO/bin/pds' deploy '$REPO' >/dev/null 2>&1"

# Sandbox runs must NOT touch the live system (units, /usr/local/bin symlinks).
assert_eq "sandbox deploy left /usr/local/bin/pds alone" \
  "/opt/pseudodragonswarm/bin/pds" "$(readlink /usr/local/bin/pds 2>/dev/null)"

finish
