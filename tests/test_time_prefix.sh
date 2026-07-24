#!/usr/bin/env bash
#% test-for: pds_time_prefix / pds_humanize_secs (lib/pdlib.sh)
# The real-world-time orientation prefix for time-initiated turns (Steve 2026-07-24).
# Hermetic: a temp SWARM_ROOT with a registry + a fake session jsonl; no live system.
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
. "$REPO/lib/pdlib.sh"
rc=0
ok(){ printf '  ok   %s\n' "$1"; }
bad(){ printf '  FAIL %s\n' "$1"; rc=1; }

# --- pds_humanize_secs ---
[ "$(pds_humanize_secs 5)" = "5s" ]      && ok "humanize 5s"      || bad "humanize 5s -> $(pds_humanize_secs 5)"
[ "$(pds_humanize_secs 300)" = "5m" ]    && ok "humanize 5m"      || bad "humanize 300 -> $(pds_humanize_secs 300)"
[ "$(pds_humanize_secs 7200)" = "2h" ]   && ok "humanize 2h"      || bad "humanize 7200 -> $(pds_humanize_secs 7200)"
[ "$(pds_humanize_secs 172800)" = "2d" ] && ok "humanize 2d"      || bad "humanize 172800 -> $(pds_humanize_secs 172800)"

# --- pds_time_prefix, with a fake brain + jsonl ---
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export SWARM_ROOT="$TMP"
mkdir -p "$TMP/state" "$TMP/brains/tbot/.claude/projects/enc"
printf 'tbot\trole\ttbot\tcore\tbrains/tbot\tuniversal\tlair\n' > "$TMP/state/bots.tsv"

# no jsonl yet -> prefix has time, no "last active"
out="$(pds_time_prefix tbot)"
case "$out" in
  "[time: "*"] ") case "$out" in *"last active"*) bad "no-jsonl should omit last-active: $out";; *) ok "no jsonl -> time only";; esac;;
  *) bad "prefix shape wrong (no jsonl): $out";;
esac

# a jsonl aged ~2h -> "last active 2h ago"
js="$TMP/brains/tbot/.claude/projects/enc/s.jsonl"; echo x > "$js"
touch -d '2 hours ago' "$js"
out="$(pds_time_prefix tbot)"
case "$out" in
  *"last active 2h ago] ") ok "2h-old jsonl -> last active 2h ago";;
  *) bad "expected 'last active 2h ago', got: $out";;
esac
case "$out" in "[time: "*) ok "carries current time";; *) bad "missing time: $out";; esac
# trailing space so it prepends cleanly
case "$out" in *"] ") ok "trailing space present";; *) bad "no trailing space: '$out'";; esac

echo; [ "$rc" = 0 ] && echo "all time-prefix tests passed" || echo "TIME-PREFIX TESTS FAILED"
exit $rc
