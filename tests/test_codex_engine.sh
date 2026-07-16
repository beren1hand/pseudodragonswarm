#!/usr/bin/env bash
# test_codex_engine.sh — the codex engine adapter (lib/engine/codex).
#
# Codex ships a real non-interactive mode (`codex exec`), so the adapter is a
# clean one-shot: read {"system","prompt"} JSON on stdin, run `codex exec
# --output-last-message FILE`, print FILE. No live codex / no auth / no network
# here — a STUB `codex` on PATH stands in for the real CLI so this runs green in
# CI. We assert the contract the framework relies on:
#   - deliver+capture: stdin JSON -> stdout reply (the stub's last-message file)
#   - the persona (system) is folded into the prompt codex actually receives
#   - --model is passed through as `-m`
#   - capture is NEVER silently empty: codex-absent AND codex-failed both yield
#     a non-empty diagnostic (degradation contract, same as the claude adapter)
set -uo pipefail
SHTEST_NAME="codex-engine"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

ADAPTER="$REPO/lib/engine/codex"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/pds-codex.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

# --- a stub `codex` that emulates `exec ... -o FILE -- PROMPT` -----------------
# Modes via PDS_TEST_CODEX_MODE: ok (write last-message) | empty (exit 0, no write)
# | fail (nonzero, no write). Records its argv to PDS_TEST_ARGV_LOG for the
# model-passthrough assertion.
STUB="$TMP/bin"; mkdir -p "$STUB"
cat > "$STUB/codex" <<'STUBEOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "${PDS_TEST_ARGV_LOG:-/dev/null}"
out=""; prompt=""; prev=""; dd=0
for a in "$@"; do
  [ "$prev" = "-o" ] && out="$a"
  if [ "$dd" = 1 ] && [ -z "$prompt" ]; then prompt="$a"; fi
  [ "$a" = "--" ] && dd=1
  prev="$a"
done
case "${PDS_TEST_CODEX_MODE:-ok}" in
  ok)    [ -n "$out" ] && printf 'STUBREPLY saw=[%s]' "$prompt" > "$out"; exit 0 ;;
  empty) exit 0 ;;
  fail)  exit 7 ;;
esac
STUBEOF
chmod 0755 "$STUB/codex"

run_adapter(){ # run_adapter <json> ; honors PATH override via $WITH_PATH
  printf '%s' "$1" | env -i PATH="$WITH_PATH" HOME="$TMP" \
    PDS_TEST_CODEX_MODE="${PDS_TEST_CODEX_MODE:-ok}" \
    PDS_TEST_ARGV_LOG="${PDS_TEST_ARGV_LOG:-}" \
    CODEX_MODEL="${CODEX_MODEL:-}" CODEX_SANDBOX="${CODEX_SANDBOX:-read-only}" \
    bash "$ADAPTER"
}

# === static shape ===========================================================
SRC="$(cat "$ADAPTER")"
check       "adapter exists + executable"          test -x "$ADAPTER"
assert_contains "drives codex exec"                "$SRC" "exec"
assert_contains "guards on codex presence"         "$SRC" "command -v codex"
assert_contains "captures via --output-last-message" "$SRC" "-o "
assert_contains "sandbox defaults to read-only"    "$SRC" "read-only"

# === deliver + capture (happy path) =========================================
WITH_PATH="$STUB:/usr/bin:/bin"
PDS_TEST_CODEX_MODE=ok
out="$(run_adapter '{"system":"SYSMARK persona","prompt":"PROMPTMARK hello"}')"
assert_contains "capture returns the stub reply"   "$out" "STUBREPLY"
assert_contains "prompt reaches codex"             "$out" "PROMPTMARK"
assert_contains "system folded into the prompt"    "$out" "SYSMARK"

# === --model passthrough ====================================================
PDS_TEST_ARGV_LOG="$TMP/argv.log"; : > "$PDS_TEST_ARGV_LOG"
CODEX_MODEL="gpt-test-x" \
  out="$(WITH_PATH="$STUB:/usr/bin:/bin" PDS_TEST_ARGV_LOG="$PDS_TEST_ARGV_LOG" CODEX_MODEL="gpt-test-x" run_adapter '{"system":"","prompt":"hi"}')"
assert_contains "CODEX_MODEL passed as -m"         "$(cat "$PDS_TEST_ARGV_LOG")" "-m gpt-test-x"
unset CODEX_MODEL

# === capture-never-empty: codex absent ======================================
# Build a PATH with the adapter's prereqs (python3 + cat, used before the guard) but
# genuinely NO codex. Do NOT use /usr/bin here — the box may now ship a real codex there,
# which would defeat the absence simulation and make the adapter hit the auth path instead.
NOCODEX="$TMP/nocodex"; mkdir -p "$NOCODEX"
# bash: env -i launches the adapter via this PATH; python3 + cat: used before the guard.
for b in bash python3 cat; do ln -sf "$(command -v "$b")" "$NOCODEX/$b"; done
WITH_PATH="$NOCODEX"
out="$(run_adapter '{"system":"","prompt":"hi"}')"
assert_contains "codex-absent degrades non-empty"  "$out" "not installed"
[ -n "$out" ] && _ok "codex-absent output is non-empty" || _no "codex-absent output is non-empty"

# === capture-never-empty: codex present but produced nothing (auth fail) =====
WITH_PATH="$STUB:/usr/bin:/bin"
PDS_TEST_CODEX_MODE=fail
out="$(run_adapter '{"system":"","prompt":"hi"}')"
assert_contains "codex-failed degrades non-empty"  "$out" "no reply"
[ -n "$out" ] && _ok "codex-failed output is non-empty" || _no "codex-failed output is non-empty"

finish
