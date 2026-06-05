#!/usr/bin/env bash
# test-forge-setup.sh — VM-free checks on the forge bring-up artifacts.
# Guards the exact bug we hit: ngircd ignores MaxNickLength unless it's in [Limits],
# silently falling back to 9 and reaping any bot whose nick is longer (hephaestus=10).
set -u
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$ROOT/share/forge/ngircd.conf"
UNIT="$ROOT/share/forge/pseudodragon-forge.service"
SETUP="$ROOT/libexec/pds-forge-setup"
fail=0
ok(){ printf '  ok  %s\n' "$1"; }
no(){ printf '  FAIL %s\n' "$1"; fail=$((fail+1)); }

echo "== forge setup artifacts =="

# 1) setup script and dispatch parse as bash
bash -n "$SETUP" 2>/dev/null && ok "pds-forge-setup is valid bash" || no "pds-forge-setup syntax"
bash -n "$ROOT/bin/pseudodragon" 2>/dev/null && ok "bin/pseudodragon is valid bash" || no "bin/pseudodragon syntax"
grep -q 'forge setup' "$ROOT/bin/pseudodragon" && ok "forge setup is dispatched" || no "forge setup not wired in dispatch"

# 2) ngircd.conf: MaxNickLength must live under [Limits], be >= 11, loopback listen
# match the ASSIGNMENT line only (not the explanatory comment, which also names the key)
mnl_section="$(awk '/^\[/{s=$0} /^[[:space:]]*MaxNickLength[[:space:]]*=/{print s}' "$CONF")"
[ "$mnl_section" = "[Limits]" ] && ok "MaxNickLength is under [Limits]" \
  || no "MaxNickLength under wrong section: '${mnl_section:-none}' (ngircd needs [Limits])"
mnl="$(awk -F= '/^[[:space:]]*MaxNickLength[[:space:]]*=/{gsub(/ /,"",$2);print $2}' "$CONF")"
{ [ -n "$mnl" ] && [ "$mnl" -ge 11 ] 2>/dev/null; } && ok "MaxNickLength=$mnl covers long bot names (cincinnatus=11)" \
  || no "MaxNickLength too small/missing: '${mnl:-none}'"
grep -qE '^\s*Listen\s*=\s*127\.0\.0\.1' "$CONF" && ok "ngircd listens on loopback only" || no "ngircd not pinned to 127.0.0.1"
grep -qE '^\s*Name\s*=' "$CONF" && ok "ngircd has a server Name" || no "ngircd missing [Global] Name"
awk '/^\[Channel\]/{c=1} c&&/#forge/{f=1} END{exit !f}' "$CONF" && ok "#forge is pre-created" || no "#forge not pre-created"

# 3) systemd unit: placeholder ExecStart, ordered after ngircd, reads forge.env
grep -q 'ExecStart=@PDSBIN@ forge' "$UNIT" && ok "unit ExecStart uses the @PDSBIN@ placeholder" || no "unit ExecStart wrong"
grep -q 'ngircd.service' "$UNIT" && ok "unit ordered after ngircd" || no "unit not ordered after ngircd"
grep -q 'EnvironmentFile=-/etc/pseudodragon/forge.env' "$UNIT" && ok "unit reads forge.env (optional)" || no "unit missing forge.env"

echo
if [ "$fail" -eq 0 ]; then echo "PASS — forge setup artifacts are sound"; else echo "FAIL — $fail check(s) failed"; fi
exit $([ "$fail" -eq 0 ] && echo 0 || echo 1)
