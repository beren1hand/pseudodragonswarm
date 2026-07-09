#!/usr/bin/env bash
# test-share.sh — `pds share` invariants: a symmetric two-party ACL drop zone (human + bot,
# nothing wider) + the secrets guard that refuses to ACL a brain. Root-gated (needs setfacl);
# skips cleanly otherwise so `tests/run` passes unprivileged.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(dirname "$HERE")"
SHARE="$REPO/libexec/pds-share"
pass=0; fail=0
ok(){ echo "  ok   $1"; pass=$((pass+1)); }
no(){ echo "  FAIL $1"; fail=$((fail+1)); }

if [ "$(id -u)" -ne 0 ]; then echo "test-share: skip (needs root for ACLs)"; exit 0; fi
command -v setfacl >/dev/null 2>&1 || { echo "test-share: skip (no setfacl)"; exit 0; }
bot="$(cut -f1 /var/lib/pseudodragonswarm/state/bots.tsv 2>/dev/null | head -1)"
{ [ -n "$bot" ] && id "$bot" >/dev/null 2>&1; } || { echo "test-share: skip (no bot to test with)"; exit 0; }
HUMAN_T="${PDS_TEST_HUMAN:-${SUDO_USER:-}}"
{ [ -n "$HUMAN_T" ] && id "$HUMAN_T" >/dev/null 2>&1; } || { echo "test-share: skip (no human user; set PDS_TEST_HUMAN)"; exit 0; }

tmp="$(mktemp -d)"; trap 'setfacl -R -b "$tmp" 2>/dev/null; rm -rf "$tmp"' EXIT
export PDS_DROP_ROOT="$tmp/drop" PDS_HUMAN="$HUMAN_T"

# 1) sharing a drop zone yields the symmetric two-party ACL — and NOTHING wider
bash "$SHARE" "$bot" >/dev/null 2>&1
acl="$(getfacl -p "$tmp/drop/$bot" 2>/dev/null || true)"
echo "$acl" | grep -q "user:$HUMAN_T:rwx"            && ok "human granted rwx"                || no "human not granted"
echo "$acl" | grep -q "user:$bot:rwx"                && ok "bot granted rwx"                  || no "bot not granted"
{ echo "$acl" | grep -q "^group::---" && echo "$acl" | grep -q "^other::---"; } \
                                                     && ok "group/other denied (nothing wider)" || no "group/other too open"
echo "$acl" | grep -q "default:user:$HUMAN_T:rwx"    && ok "default ACL set (umask-proof new files)" || no "no default ACL"

# 2) the secrets guard refuses a brain-like path (one that holds .claude)
brain="$tmp/fakebrain"; mkdir -p "$brain/.claude"
if bash "$SHARE" "$bot" "$brain" >/dev/null 2>&1; then no "secrets guard let a brain through"; else ok "secrets guard refuses a path with .claude"; fi

echo "pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
