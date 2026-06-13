#!/usr/bin/env bash
# tests/vm-smoke.sh <vmname> [--full] — run from the HOST to verify a VM swarm is set
# up and working. Structural + security + per-bot checks always run (ONE ssh round-trip,
# fast); --full adds a live engine round-trip (slow; needs an authenticated engine).
#
# Self-contained: reads the VM's vm.conf and ssh's in directly. Run with sudo (the
# per-VM ssh key is root-owned). TAP-style output; exits nonzero if any check fails.
#
#   sudo tests/vm-smoke.sh swarm           # structural battery (fast)
#   sudo tests/vm-smoke.sh swarm --full    # + a live "say" round-trip
set -uo pipefail
NAME="${1:?usage: sudo tests/vm-smoke.sh <vmname> [--full]}"; shift || true
FULL=0; for a in "$@"; do [ "$a" = --full ] && FULL=1; done

CONF="/var/lib/pseudodragonswarm/vm/$NAME/vm.conf"
[ -f "$CONF" ] || { echo "vm-smoke: no VM named '$NAME' ($CONF missing)"; exit 2; }
. "$CONF"
IP="$(virsh -q domifaddr "$DOMAIN" --source lease 2>/dev/null | grep -oE '192\.168\.122\.[0-9]+' | head -1)"
[ -n "${IP:-}" ] || { echo "vm-smoke: VM '$NAME' has no IP (is it running?)"; exit 2; }
SSHO=(-i "$KEY" -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10 -o BatchMode=yes)
ssh_vm(){ ssh "${SSHO[@]}" "dev@$IP" "$@"; }

# ---- the in-VM battery: runs as root (sudo bash -s), emits TAP + an in-vm timing line ----
BATTERY='
n=0; pass=0
t(){ n=$((n+1)); if eval "$2" >/dev/null 2>&1; then pass=$((pass+1)); printf "ok %d - %s\n" "$n" "$1"; else printf "not ok %d - %s\n" "$n" "$1"; fi; }
ts=$(date +%s%3N)
# --- framework + system ---
t "cli on PATH"                   "command -v pseudodragonswarm"
t "swarm root present"            "[ -d /var/lib/pseudodragonswarm/brains ]"
t "config present"                "[ -f /etc/pseudodragonswarm/pds.conf ]"
t "group pseudodragonswarm exists"     "getent group pseudodragonswarm"
t "nexus user exists"            "id nexus"
t "nexus service active"         "systemctl is-active --quiet pds-nexus"
t "shared scaffold deployed"      "[ -f /opt/pseudodragonswarm/share/CLAUDE.md ]"
t "shared scaffold root-owned/ro" "[ \"$(stat -c %U:%a /opt/pseudodragonswarm/share/CLAUDE.md)\" = root:644 ]"
. /etc/pseudodragonswarm/pds.conf 2>/dev/null; ENG="${ENGINE:-claude}"
t "engine binary present ($ENG)"  "command -v $ENG"
[ "$ENG" = claude ] && t "engine runnable by a bot uid" "sudo -u pds-hephaestus env HOME=/tmp $ENG --version"
# --- per-bot ---
for b in $(cut -f1 /var/lib/pseudodragonswarm/state/bots.tsv 2>/dev/null); do
  br="/var/lib/pseudodragonswarm/brains/$b"
  t "bot $b: unix user"           "id pds-$b"
  t "bot $b: brain dir"           "[ -d $br ]"
  t "bot $b: service active"      "systemctl is-active --quiet pds-bot@$b"
  t "bot $b: CLAUDE.md @imports scaffold" "grep -q /opt/pseudodragonswarm/share/CLAUDE.md $br/CLAUDE.md"
  t "bot $b: mind present"  "[ -d $br/mind ]"
  # security invariants (the injection guard): brain not group-writable, inbox is, canon locked
  t "bot $b: brain NOT group-writable" "[ \"$(stat -c %A $br | cut -c6)\" = - ]"
  t "bot $b: inbox group-writable"     "[ \"$(stat -c %A $br/inbox | cut -c6)\" = w ]"
  t "bot $b: canon not group-writable" "[ \"$(stat -c %A $br/soul.md | cut -c6)\" = - ]"
done
# --- health ---
t "doctor passes"                 "pds doctor"
te=$(date +%s%3N)
printf "# %d/%d checks passed  (%dms in-vm)\n" "$pass" "$n" "$((te-ts))"
[ "$pass" = "$n" ]
'

echo "── pseudodragon VM smoke test: $NAME ($IP) ──"
h0=$(date +%s%3N)
out="$(printf '%s' "$BATTERY" | ssh_vm 'sudo bash -s' 2>/dev/null)"; rc=$?
h1=$(date +%s%3N)
printf '%s\n' "$out"
echo "── structural battery: $((h1-h0))ms host-observed (incl ssh) ──"

if [ "$FULL" = 1 ]; then
  echo "── functional: live engine round-trip ──"
  f0=$(date +%s%3N)
  reply="$(ssh_vm 'sudo timeout 90 pds say hephaestus "Reply with the single word: pong."' 2>/dev/null | tail -2)"
  f1=$(date +%s%3N)
  if [ -n "$reply" ] && ! printf '%s' "$reply" | grep -qiE 'not authenticated|engine error|not installed|no reply'; then
    printf 'ok - functional engine round-trip\n    reply: %s\n' "$reply"
  else
    printf 'not ok - functional engine round-trip (engine not authenticated yet?)\n    reply: %s\n' "${reply:-<none>}"; rc=1
  fi
  echo "── functional round-trip: $((f1-f0))ms ──"
fi
exit $rc
