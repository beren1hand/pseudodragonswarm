#!/usr/bin/env bash
# test_mail_roundtrip.sh — bot-to-bot mail round-trip against the REAL pdlib.sh.
# Sources lib/pdlib.sh, points SWARM_ROOT at a throwaway temp dir, and exercises
# pds_msg_write (the atomic tmp+mv delivery into <to>/inbox) + the registry helpers
# + the message file format from SPEC.md. No root, no services — pure filesystem.
set -uo pipefail
SHTEST_NAME="mail-roundtrip"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

# --- a hermetic swarm root --------------------------------------------------
TMP="$(mktemp -d "${TMPDIR:-/tmp}/pds-mailtest.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
export PDS_CONF="$TMP/pseudodragon.conf"   # absent -> pds_load_config uses defaults
export SWARM_ROOT="$TMP/srv"
export GROUP="$(id -gn)"                   # use the caller's own group (no chgrp needed)
export USER_PREFIX="pds-"

# Source the real library + load config (defaults fill the rest).
# shellcheck source=/dev/null
. "$REPO/lib/pdlib.sh"
pds_load_config

# pds_load_config defaults SWARM_ROOT only if unset; we exported ours, so it wins.
assert_eq "SWARM_ROOT honored from env" "$TMP/srv" "$SWARM_ROOT"
assert_eq "pds_user prefixes the bot name" "pds-arges" "$(pds_user arges)"
assert_eq "pds_brain resolves under swarm root" "$SWARM_ROOT/brains/arges" "$(pds_brain arges)"

# --- the recipient must have an inbox before delivery -----------------------
mkdir -p "$(pds_brain brontes)/inbox"
mkdir -p "$SWARM_ROOT/comms/router/inbox"

# 1) deliver a bot->bot message and capture the path it reports
OUT="$(pds_msg_write arges brontes "weld check" none thread-1 "is the fsync path clean?")"
check "pds_msg_write returned a path" test -n "$OUT"
check "delivered file exists" test -f "$OUT"
assert_contains "delivered into recipient inbox" "$OUT" "/brains/brontes/inbox/"
assert_contains "filename carries the sender" "$(basename "$OUT")" "__from-arges.msg"

# 2) the file format matches SPEC.md (header block + --- + body)
RAW="$(cat "$OUT")"
assert_contains "header: from" "$RAW" "from: arges"
assert_contains "header: to"   "$RAW" "to: brontes"
assert_contains "header: subject" "$RAW" "subject: weld check"
assert_contains "header: thread" "$RAW" "thread: thread-1"
assert_contains "header: reply_to" "$RAW" "reply_to: none"
assert_contains "header: date (iso)" "$RAW" "date: 20"
assert_contains "body delimiter present" "$RAW" $'\n---\n'
assert_contains "body preserved" "$RAW" "is the fsync path clean?"

# 3) atomic delivery: no leftover dotfile temp in the inbox
LEFTOVERS="$(find "$(pds_brain brontes)/inbox" -maxdepth 1 -name '.tmp.*' | wc -l)"
assert_eq "no .tmp leftovers (atomic mv)" "0" "$LEFTOVERS"

# 4) to:router / to:swarm route to comms/router/inbox, not a brain
OUTR="$(pds_msg_write arges router "" none "" "undirected: who handles backups?")"
assert_contains "router-bound mail lands in comms/router/inbox" "$OUTR" "/comms/router/inbox/"
OUTS="$(pds_msg_write arges swarm "" none "" "broadcast")"
assert_contains "swarm-bound mail lands in comms/router/inbox" "$OUTS" "/comms/router/inbox/"

# 5) delivery to a recipient with NO inbox fails loudly (returns nonzero)
not_check "delivery to unknown recipient (no inbox) fails" \
  pds_msg_write arges ghostbot "" none "" "nobody home"

# 6) registry round-trip: register then read back
pds_register_bot arges sysadmin pds-arges core
pds_register_bot brontes sysassist pds-brontes core
assert_contains "pds_bots lists registered bot" "$(pds_bots)" "arges"
assert_eq "pds_bot_role reads role from registry" "sysassist" "$(pds_bot_role brontes)"
# re-register same name must NOT duplicate the row
pds_register_bot arges sysadmin pds-arges core
COUNT="$(grep -c '^arges	' "$(pds_registry)")"
assert_eq "re-register does not duplicate the row" "1" "$COUNT"

finish
