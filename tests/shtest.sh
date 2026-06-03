#!/usr/bin/env bash
# shtest.sh — a 30-line test harness for the bash-side checks. No bats dependency
# (bats isn't a battle-hardened base-system dep). Source me, then call:
#   it "description" && { ...assertions...; }   is overkill — instead use:
#   check "desc" <cmd...>            pass if <cmd> exits 0
#   assert_eq "desc" EXPECTED ACTUAL
#   assert_contains "desc" HAYSTACK NEEDLE
#   skip "desc" "reason"
# Then call `finish` to print the tally and exit nonzero on any failure.
set -uo pipefail
SHTEST_PASS=0 SHTEST_FAIL=0 SHTEST_SKIP=0

_ok(){ printf '  ok   %s\n' "$1"; SHTEST_PASS=$((SHTEST_PASS+1)); }
_no(){ printf '  FAIL %s\n' "$1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; SHTEST_FAIL=$((SHTEST_FAIL+1)); }

check(){ local d="$1"; shift; if "$@" >/dev/null 2>&1; then _ok "$d"; else _no "$d" "command failed: $*"; fi; }
not_check(){ local d="$1"; shift; if "$@" >/dev/null 2>&1; then _no "$d" "command unexpectedly succeeded: $*"; else _ok "$d"; fi; }
assert_eq(){ if [ "$2" = "$3" ]; then _ok "$1"; else _no "$1" "expected [$2] got [$3]"; fi; }
assert_contains(){ case "$2" in *"$3"*) _ok "$1";; *) _no "$1" "[$2] does not contain [$3]";; esac; }
assert_not_contains(){ case "$2" in *"$3"*) _no "$1" "[$2] unexpectedly contains [$3]";; *) _ok "$1";; esac; }
skip(){ printf '  SKIP %s (%s)\n' "$1" "${2:-}"; SHTEST_SKIP=$((SHTEST_SKIP+1)); }

finish(){
  printf -- '---- %s ----\n' "${SHTEST_NAME:-shtest}"
  printf 'pass=%d fail=%d skip=%d\n' "$SHTEST_PASS" "$SHTEST_FAIL" "$SHTEST_SKIP"
  [ "$SHTEST_FAIL" -eq 0 ]
}
