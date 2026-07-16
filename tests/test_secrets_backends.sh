#!/usr/bin/env bash
# test_secrets_backends.sh — the secrets seam (lib/secrets/<backend>).
#
# Both backends define _secret_get/_secret_set over a real store (pass / 1Password). We do NOT
# touch a real store here: a STUB `pass`/`op` on PATH records the argv it was called with, so we
# assert the seam maps a logical path to the RIGHT underlying command + argument — the contract
# every `op-secret`/`op-exec` caller depends on. A wrong mapping = a bot reads the wrong secret.
set -uo pipefail
SHTEST_NAME="secrets-backends"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/pds-secrets.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
STUB="$TMP/bin"; mkdir -p "$STUB"
ARGV="$TMP/argv"

# A stub that logs "cmd <args>" to $ARGV and prints a marker (so _secret_get has output).
cat > "$STUB/pass" <<EOF
#!/usr/bin/env bash
echo "pass \$*" >> "$ARGV"
echo "SECRETVALUE"
EOF
cat > "$STUB/op" <<EOF
#!/usr/bin/env bash
echo "op \$*" >> "$ARGV"
echo "SECRETVALUE"
EOF
chmod +x "$STUB/pass" "$STUB/op"

# --- pass backend ------------------------------------------------------------
: > "$ARGV"
out="$(PATH="$STUB:$PATH" PASSWORD_STORE_DIR="$TMP/store" GNUPGHOME="$TMP/gnupg" \
      bash -c '. "$1"; _secret_get "router/Telegram-Jane"' _ "$REPO/lib/secrets/pass")"
assert_eq       "pass: _secret_get returns the store value"  "SECRETVALUE" "$out"
assert_contains "pass: calls 'pass show <path>'"             "$(cat "$ARGV")" "pass show router/Telegram-Jane"

: > "$ARGV"
PATH="$STUB:$PATH" PASSWORD_STORE_DIR="$TMP/store" GNUPGHOME="$TMP/gnupg" \
  bash -c '. "$1"; _secret_set "router/New-Item" "s3kr3t"' _ "$REPO/lib/secrets/pass"
assert_contains "pass: _secret_set calls 'pass insert -m -f <path>'" "$(cat "$ARGV")" "pass insert -m -f router/New-Item"

# --- onepassword backend -----------------------------------------------------
: > "$ARGV"
out="$(PATH="$STUB:$PATH" bash -c '. "$1"; _secret_get "Sysadmins/Semantic Scholar/credential"' _ "$REPO/lib/secrets/onepassword")"
assert_eq       "op: _secret_get returns the item value"     "SECRETVALUE" "$out"
assert_contains "op: calls 'op read op://<path>'"            "$(cat "$ARGV")" "op read op://Sysadmins/Semantic Scholar/credential"

# op _secret_set is intentionally a no-op stub in v0 (managed in the 1Password app) -> nonzero
if PATH="$STUB:$PATH" bash -c '. "$1"; _secret_set "x" "y"' _ "$REPO/lib/secrets/onepassword" 2>/dev/null; then
  _no "op: _secret_set is a guarded no-op (returns nonzero)"
else
  _ok "op: _secret_set is a guarded no-op (returns nonzero)"
fi

# --- a missing secret prints nothing (the contract callers rely on) ----------
# The real `pass show` exits nonzero on a miss; the RELIABLE contract is that _secret_get
# emits NO value (callers gate on `[ -n "$val" ]`). We stub stderr chatter too, so a miss must
# yield an empty stdout — never a partial/garbled value that a caller might use as a secret.
cat > "$STUB/pass" <<'EOF'
#!/usr/bin/env bash
echo "gpg: decryption failed" >&2   # real pass writes noise to stderr on a miss
exit 1
EOF
chmod +x "$STUB/pass"
out="$(PATH="$STUB:$PATH" PASSWORD_STORE_DIR="$TMP/s" GNUPGHOME="$TMP/g" \
      bash -c '. "$1"; _secret_get "missing/item"' _ "$REPO/lib/secrets/pass" 2>/dev/null)"
assert_eq "pass: a missing secret yields empty stdout (no value leaks)" "" "$out"

finish
