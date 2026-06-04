#!/usr/bin/env bash
# test_keytab.sh — invariants of the shared-Claude-keytab distribution.
# Sources the REAL keytab logic (tests/fixtures/auth_all_block.sh, a verbatim copy
# of /tmp/auth_all_block.sh) on top of the REAL lib/pdlib.sh, against a temp swarm.
#
# Two tiers:
#   (A) PURE-LOGIC, no root: _resolve_ccd resolution + auth-status detection +
#       the SEAL (mode 600) + selective (claude-only) distribution. To make
#       `install -o <user>` succeed without privilege, the non-root tier registers
#       one bot whose Unix user is the CALLER's own username (chown-to-self is allowed).
#   (B) FULL ownership invariants (sealed copy owned by a PEER uid; peer-cannot-read)
#       need root for cross-user chown — SKIPPED unless run as root / PDS_TEST_ROOT=1.
set -uo pipefail
SHTEST_NAME="keytab"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/pds-keytab.XXXXXX")"
EPHEMERAL_USERS=""        # test-created system users to delete on exit (root tier only)
cleanup(){ rm -rf "$TMP"; for u in $EPHEMERAL_USERS; do userdel "$u" >/dev/null 2>&1 || true; done; }
trap cleanup EXIT

export PDS_CONF="$TMP/pseudodragon.conf"
export SWARM_ROOT="$TMP/srv"
export GROUP="$(id -gn)"
export USER_PREFIX="pds-"
export PDS_KEYTAB="$TMP/keytab"
export ENGINE="claude"
ME="$(id -un)"
IS_ROOT=0; { [ "$(id -u)" -eq 0 ] || [ "${PDS_TEST_ROOT:-0}" = 1 ]; } && IS_ROOT=1

# shellcheck source=/dev/null
. "$REPO/lib/pdlib.sh"; pds_load_config
# Stub `die` to EXIT (matching the real CLI) — keytab guards rely on exit, not return.
die(){ echo "die: $*" >&2; exit 1; }
# shellcheck source=/dev/null
. "$HERE/fixtures/auth_all_block.sh"                    # the real _resolve_ccd / _distribute_keytab

# --- registry + brains ------------------------------------------------------
# claudebot: a dedicated-user claude bot. Its Unix user is pds-arges under root,
#   or the caller's own user under non-root (so install -o succeeds).
# echo: an OLLAMA bot -> must be SKIPPED by distribution.
mkdir -p "$SWARM_ROOT/state"
REG="$(pds_registry)"
# The keytab's `install -o <user>` needs <user> to be a REAL account. Pick users
# that actually exist: under non-root, the caller (chown-to-self is allowed); under
# root, real `pds-arges`/`pds-forum` if present, else ephemeral test users we create
# and delete on exit (gives genuine cross-uid peer-cannot-read coverage).
ensure_user(){ id "$1" >/dev/null 2>&1 || { useradd -r -M -s /usr/sbin/nologin "$1" 2>/dev/null && EPHEMERAL_USERS="$EPHEMERAL_USERS $1"; }; }
if [ "$IS_ROOT" -eq 1 ]; then
  CB_USER="pds-arges"; SHARED_USER="pds-forum"
  ensure_user "$CB_USER"; ensure_user "$SHARED_USER"
else
  CB_USER="$ME"; SHARED_USER="$ME"
fi
{
  printf 'arges\tsysadmin\t%s\tcore\n' "$CB_USER"
  printf 'echo\tassistant\tpd-echo\tcore\n'
} > "$REG"
mkdir -p "$(pds_brain arges)" "$(pds_brain echo)"
printf 'ENGINE=ollama\n' > "$(pds_brain echo)/engine.conf"     # echo opts out of claude

# === (A) resolution logic ===================================================
# _resolve_ccd's rule: if the registry user == pds-<name> (a dedicated user) the ccd
# is brain/.claude; otherwise (a shared/foreign account) it is .shared/<user>/.claude.
_resolve_ccd arges
assert_eq "bot user comes from the registry" "$CB_USER" "$R_USER"
if [ "$CB_USER" = "$(pds_user arges)" ]; then
  assert_eq "dedicated-user bot: ccd is brain/.claude" "$(pds_brain arges)/.claude" "$R_CCD"
else
  assert_eq "non-dedicated user: ccd is .shared/<user>/.claude" \
    "$SWARM_ROOT/.shared/$CB_USER/.claude" "$R_CCD"
fi

# A shared-account bot (registry user != pds-<name>) resolves into .shared/<user>.
printf 'socrates\tphilosopher\t%s\tautophil\n' "$SHARED_USER" >> "$REG"
_resolve_ccd socrates
assert_eq "shared-account bot: R_USER from registry" "$SHARED_USER" "$R_USER"
assert_eq "shared-account bot: ccd under .shared/<user>" \
  "$SWARM_ROOT/.shared/$SHARED_USER/.claude" "$R_CCD"

assert_eq "_bot_engine: claude default" "claude" "$(_bot_engine arges)"
assert_eq "_bot_engine: per-bot engine.conf override wins" "ollama" "$(_bot_engine echo)"

# === auth-status detection (mirror of cmd_auth_status's find expression) =====
authed(){ find "$1" -maxdepth 1 -type f ! -name settings.json 2>/dev/null | grep -q .; }
ASDIR="$TMP/asprobe/.claude"; mkdir -p "$ASDIR"
printf '{}' > "$ASDIR/settings.json"
not_check "settings.json alone => NOT authed" authed "$ASDIR"
printf 'creds' > "$ASDIR/.credentials.json"
check "a credential file => authed" authed "$ASDIR"

# === (B) distribution =======================================================
# missing master => _distribute_keytab must die (run in a subshell so its exit
# is contained and we can observe the nonzero status).
not_check "_distribute_keytab dies with no master credential" \
  bash -c '. "'"$REPO"'/lib/pdlib.sh"; pds_load_config; die(){ exit 1; }; . "'"$HERE"'/fixtures/auth_all_block.sh"; _distribute_keytab'

mkdir -p "$PDS_KEYTAB/.claude"
printf 'MASTER-CRED' > "$PDS_KEYTAB/.credentials.json"

OUT="$(_distribute_keytab 2>&1)"
assert_contains "distribute reports the claude bots keyed" "$OUT" "claude bot(s) keyed"

# Read the sealed copy from the path _distribute_keytab actually used for this bot
# (R_CCD, as resolved by the real _resolve_ccd — brain/.claude for a dedicated user,
# .shared/<user>/.claude for a shared account). Under non-root the registry user is
# the caller, so arges resolves to the shared-account branch; under root it's pds-arges
# in brain/.claude. Either way, the SEAL invariants must hold on the resolved path.
_resolve_ccd arges
AC="$R_CCD/.credentials.json"
check "claude bot got a sealed copy (at its resolved .claude)" test -f "$AC"
assert_eq "sealed copy is mode 600 (the seal)" "600" "$(stat -c '%a' "$AC" 2>/dev/null)"
assert_eq "sealed copy content == master" "MASTER-CRED" "$(cat "$AC" 2>/dev/null)"
assert_eq "sealed copy owned by the bot's user" "$CB_USER" "$(stat -c '%U' "$AC" 2>/dev/null)"
assert_eq "the .claude dir is locked to 700" "700" "$(stat -c '%a' "$R_CCD" 2>/dev/null)"
_resolve_ccd echo
not_check "ollama bot 'echo' is NOT keyed" test -f "$R_CCD/.credentials.json"

if [ "$IS_ROOT" -eq 1 ] && [ "$SHARED_USER" != "$ME" ]; then
  # cross-uid: the shared-account bot's copy is owned by its OWN (peer) uid, 600,
  # so a different bot cannot read it at rest.
  _resolve_ccd socrates
  SC="$R_CCD/.credentials.json"
  check "shared-account bot got a sealed copy" test -f "$SC"
  assert_eq "shared copy owned by the peer ($SHARED_USER), not the reader" "$SHARED_USER" "$(stat -c '%U' "$SC" 2>/dev/null)"
  assert_eq "shared copy is mode 600 (no group/other read => peer cannot read)" "600" "$(stat -c '%a' "$SC" 2>/dev/null)"
  # mechanical peer-cannot-read: a 600 file owned by SHARED_USER is unreadable to a
  # DIFFERENT unprivileged uid. Prove it by reading as the OTHER bot's user.
  if id "$CB_USER" >/dev/null 2>&1 && [ "$CB_USER" != "$SHARED_USER" ]; then
    not_check "peer ($CB_USER) cannot read $SHARED_USER's sealed credential" \
      sudo -n -u "$CB_USER" cat "$SC"
  else
    skip "peer-cannot-read live read" "need two distinct ownable users"
  fi
else
  skip "peer-cannot-read (cross-uid ownership)" "needs root + distinct ownable peer users"
fi

finish
