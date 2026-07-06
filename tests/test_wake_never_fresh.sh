#!/usr/bin/env bash
# test_wake_never_fresh.sh — charter ruling 1: wake resumes, never reincarnates.
# pds-remote-launch is the one enforcement point; drive it with a fake `claude`
# (and a fake `pds` so failure alerts don't send real mail) and assert:
#   - resume flags + hard failure  -> plain try, wake-prompt try, marker, exit 86,
#                                     and NEVER a call without --continue
#   - resume flags + 2nd-try success -> thread resumed via the wake prompt, no marker
#   - no resume flags (birth)       -> exactly one call, fresh is correct here
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
mkdir -p "$T/bin" "$T/logs" "$T/work" "$T/state"

# fake claude: records each invocation's argv; exit code from $T/rc (one per line)
cat > "$T/bin/claude" <<'FAKE'
#!/usr/bin/env bash
echo "$@" >> "$FAKE_CALLS"
rc="$(head -n1 "$FAKE_RC" 2>/dev/null)"; sed -i 1d "$FAKE_RC" 2>/dev/null
exit "${rc:-0}"
FAKE
# fake pds: record msg sends, succeed
cat > "$T/bin/pds" <<'FAKE'
#!/usr/bin/env bash
echo "$@" >> "$FAKE_MAIL"
exit 0
FAKE
chmod +x "$T/bin/claude" "$T/bin/pds"
export PATH="$T/bin:$PATH" FAKE_CALLS="$T/calls" FAKE_RC="$T/rc" FAKE_MAIL="$T/mail" SWARM_ROOT="$T"

L="$REPO/libexec/pds-remote-launch"

# --- case 1: resume fails hard (both tries) -> hold + page, never fresh --------
: > "$T/calls"; : > "$T/mail"; printf '1\n1\n' > "$T/rc"
"$L" tbot tbot "$T/work" "$T/logs/tbot.log" -- --continue --dangerously-skip-permissions >/dev/null 2>&1
rc=$?
assert_eq "hard failure exits 86 (held)" "86" "$rc"
assert_eq "exactly two launch attempts" "2" "$(wc -l < "$T/calls")"
check "1st attempt is the plain resume"   grep -q -- '--continue' <(sed -n 1p "$T/calls")
check "2nd attempt carries the wake prompt" grep -q 'pds wake' <(sed -n 2p "$T/calls")
check "NO attempt ever dropped --continue" bash -c "! grep -vc -- '--continue' '$T/calls' | grep -qv '^0$'"
check "wake-failed marker dropped"        test -f "$T/state/wake-failed/tbot"
check "engineers were paged (scotty)"     grep -q 'scotty' "$T/mail"

# --- case 2: plain fails (clean-end marker case), wake-prompt try succeeds -----
: > "$T/calls"; : > "$T/mail"; rm -f "$T/state/wake-failed/tbot"; printf '1\n0\n' > "$T/rc"
"$L" tbot tbot "$T/work" "$T/logs/tbot.log" -- --continue >/dev/null 2>&1
assert_eq "recovers via the wake prompt (exit 0)" "0" "$?"
check "no marker after recovery"          bash -c "! test -f '$T/logs/tbot.wake-failed'"
check "no mail after recovery"            bash -c "! test -s '$T/mail'"

# --- case 3: birth (no resume flags) -> one fresh call is correct --------------
: > "$T/calls"; printf '0\n' > "$T/rc"
"$L" tbot tbot "$T/work" "$T/logs/tbot.log" -- --dangerously-skip-permissions >/dev/null 2>&1
assert_eq "birth launches exactly once" "1" "$(wc -l < "$T/calls")"

finish
