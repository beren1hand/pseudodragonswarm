#!/usr/bin/env bash
# test_registry.sh — registry (state/bots.tsv) invariants, with a focus on the
# col5 "home" relocation field and the bug that re-created default-path brains.
#
# THE BUG (2026-06-14): pds_register_bot wrote col5 from "${5:-}", so any caller
# that re-registered a bot WITHOUT passing the home (the idempotent new-bot
# branch, re-scaffold, keytab sweeps) silently blanked the relocated home. That
# pointed pds_brain back at the default brains/<name>, and the next keytab
# distribute then mkdir'd a stray default-path .claude for every relocated bot.
# Fix: pds_register_bot PRESERVES an existing col5 when arg5 is omitted.
#
# Pure-logic, no root. Sources the real lib/pdlib.sh against a temp swarm.
set -uo pipefail
SHTEST_NAME="registry"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

TMP="$(mktemp -d "${TMPDIR:-/tmp}/pds-registry.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

export PDS_CONF="$TMP/pds.conf"
export SWARM_ROOT="$TMP/srv"
export USER_PREFIX=""
mkdir -p "$SWARM_ROOT/state"

# shellcheck source=/dev/null
. "$REPO/lib/pdlib.sh"; pds_load_config

col5(){ awk -F'\t' -v n="$1" '$1==n{print $5; exit}' "$(pds_registry)"; }

# --- baseline: register a fresh bot (no home) -> default brain ---------------
pds_register_bot hephaestus sysadmin hephaestus core
assert_eq "fresh register leaves col5 empty" "" "$(col5 hephaestus)"
assert_eq "pds_brain defaults to brains/<name>" \
  "$SWARM_ROOT/brains/hephaestus" "$(pds_brain hephaestus)"

# --- relocate (explicit home) -----------------------------------------------
pds_set_bot_home hephaestus brains/sysadmins/hephaestus_artificer
assert_eq "set_bot_home writes col5" \
  "brains/sysadmins/hephaestus_artificer" "$(col5 hephaestus)"
assert_eq "pds_brain follows col5 after relocate" \
  "$SWARM_ROOT/brains/sysadmins/hephaestus_artificer" "$(pds_brain hephaestus)"

# --- THE REGRESSION: re-register WITHOUT home must NOT un-relocate -----------
pds_register_bot hephaestus sysadmin hephaestus core
assert_eq "re-register (no arg5) PRESERVES relocated home" \
  "brains/sysadmins/hephaestus_artificer" "$(col5 hephaestus)"
assert_eq "pds_brain still resolves to relocated path after re-register" \
  "$SWARM_ROOT/brains/sysadmins/hephaestus_artificer" "$(pds_brain hephaestus)"

# --- explicit home still wins (intentional re-home) -------------------------
pds_register_bot hephaestus sysadmin hephaestus core brains/elsewhere/heph
assert_eq "explicit arg5 overrides existing home" \
  "brains/elsewhere/heph" "$(col5 hephaestus)"

# --- registry stays well-formed: exactly one row, 5 columns -----------------
assert_eq "exactly one row for the bot" "1" \
  "$(awk -F'\t' '$1=="hephaestus"' "$(pds_registry)" | wc -l | tr -d ' ')"
assert_eq "row has 7 tab-separated columns (…mind, host)" "7" \
  "$(awk -F'\t' '$1=="hephaestus"{print NF; exit}' "$(pds_registry)")"

# --- host column (col7): set, preserved on re-register, local filtering -----
pds_register_bot faraway sysadmin faraway core "" universal cloud
assert_eq "host lands in col7" "cloud" "$(pds_bot_host faraway)"
pds_register_bot faraway sysadmin faraway core     # re-touch without host
assert_eq "host preserved across re-register" "cloud" "$(pds_bot_host faraway)"
assert_not_contains "remote bot invisible to pds_bots (local roster)" \
  " $(pds_bots | tr '\n' ' ') " " faraway "
check "remote bot visible to pds_bot_known (mail addressing)" pds_bot_known faraway

# --- a second bot's home is untouched by the first's re-registration --------
pds_register_bot jane assistant jane core brains/personal/jane_assistant
pds_register_bot hephaestus sysadmin hephaestus core   # re-touch heph
assert_eq "neighbor row preserved across re-register" \
  "brains/personal/jane_assistant" "$(col5 jane)"

# --- leash detection (anvil restrict marker) --------------------------------
mkdir -p "$SWARM_ROOT/state/anvil"
assert_eq "marker path is under state/anvil" \
  "$SWARM_ROOT/state/anvil/hephaestus.restrict" "$(pds_leash_marker hephaestus)"
not_check "unleashed when no marker" pds_is_leashed hephaestus
: > "$SWARM_ROOT/state/anvil/hephaestus.restrict"
check "leashed when marker present" pds_is_leashed hephaestus
rm -f "$SWARM_ROOT/state/anvil/hephaestus.restrict"
not_check "unleashed again after marker removed" pds_is_leashed hephaestus

# --- pds_launch_flags: the ONE resolver both launch paths use ----------------
mkdir -p "$SWARM_ROOT/brains/sysadmins/hephaestus_artificer" "$SWARM_ROOT/brains/personal/jane_assistant"
pds_register_bot hephaestus sysadmin hephaestus core brains/sysadmins/hephaestus_artificer
pds_register_bot jane assistant jane core brains/personal/jane_assistant
HCONF="$SWARM_ROOT/brains/sysadmins/hephaestus_artificer/engine.conf"
JCONF="$SWARM_ROOT/brains/personal/jane_assistant/engine.conf"
printf 'ENGINE=claude\nPERMS=skip\n' > "$HCONF"
printf 'ENGINE=claude\nPERMS=profile\n' > "$JCONF"
assert_eq "sysadmin -> continue + bypass" \
  "--continue --dangerously-skip-permissions" "$(pds_launch_flags hephaestus)"
assert_eq "profile bot -> continue, no bypass" "--continue" "$(pds_launch_flags jane)"
printf 'ENGINE=claude\nPERMS=profile\nCONTINUE=0\n' > "$JCONF"
assert_eq "CONTINUE=0 on-demand -> empty flags" "" "$(pds_launch_flags jane)"
printf 'ENGINE=claude\nPERMS=skip\nSESSION=abc-123\n' > "$HCONF"
assert_eq "SESSION -> resume + bypass" \
  "--resume abc-123 --dangerously-skip-permissions" "$(pds_launch_flags hephaestus)"
printf 'ENGINE=claude\nPERMS=profile\nCLAUDE_MODEL=claude-opus-4-8\n' > "$JCONF"
assert_eq "CLAUDE_MODEL -> --model" "--continue --model claude-opus-4-8" "$(pds_launch_flags jane)"
# anvil leash overrides everything — bypass is NEVER applied while leashed
printf 'ENGINE=claude\nPERMS=skip\n' > "$HCONF"
: > "$SWARM_ROOT/state/anvil/hephaestus.restrict"
printf '{}' > "$SWARM_ROOT/state/anvil/restricted.settings.json"
assert_eq "leash overrides bypass" \
  "--continue --permission-mode dontAsk --settings $SWARM_ROOT/state/anvil/restricted.settings.json" \
  "$(pds_launch_flags hephaestus)"
rm -f "$SWARM_ROOT/state/anvil/hephaestus.restrict"

# --- pds_desk resolver (instance desk = persona on a project) -----------------
assert_eq "pds_desk -> projects/<proj>/.bots/<persona>" \
  "$SWARM_ROOT/projects/emptiness/.bots/sangha" "$(pds_desk sangha emptiness)"

# --- pds_project_from_cwd: cwd anywhere in a project tree -> the FIRST child of projects/ ------
mkdir -p "$SWARM_ROOT/projects/emptiness/drafts/deep/sub" "$SWARM_ROOT/projects/emptiness/.bots/sangha/work" "$SWARM_ROOT/brains/sangha"
assert_eq "at the project root -> project name" "emptiness" \
  "$(cd "$SWARM_ROOT/projects/emptiness" && pds_project_from_cwd)"
assert_eq "deep subdir -> still the project (first child of projects/)" "emptiness" \
  "$(cd "$SWARM_ROOT/projects/emptiness/drafts/deep/sub" && pds_project_from_cwd)"
assert_eq "inside a desk -> still the project" "emptiness" \
  "$(cd "$SWARM_ROOT/projects/emptiness/.bots/sangha/work" && pds_project_from_cwd)"
assert_eq "outside projects/ (a brain) -> empty (singleton)" "" \
  "$(cd "$SWARM_ROOT/brains/sangha" && pds_project_from_cwd)"
assert_eq "at projects/ itself (no project component) -> empty" "" \
  "$(cd "$SWARM_ROOT/projects" && pds_project_from_cwd)"

# --- mind (col6): declared continuity scope, preserved across re-register ---------------------
pds_register_bot mira assistant mira core brains/m sangha-ish 2>/dev/null  # arg6 bad? no, it is the mind
pds_set_bot_mind mira threaded
assert_eq "pds_bot_mind reads col6" "threaded" "$(pds_bot_mind mira)"
pds_register_bot mira assistant mira core   # re-register WITHOUT mind -> must preserve
assert_eq "re-register (no arg6) PRESERVES mind" "threaded" "$(pds_bot_mind mira)"
assert_eq "re-register also preserved home" "brains/m" "$(col5 mira)"
pds_register_bot mira assistant mira core "" universal   # explicit arg6 overrides
assert_eq "explicit arg6 overrides mind" "universal" "$(pds_bot_mind mira)"
assert_eq "legacy/unknown bot defaults to universal" "universal" "$(pds_bot_mind nobody)"

# --- pds_safe_continue: never --continue into a nonexistent conversation -----
TCWD="$SWARM_ROOT/projects/foo/.bots/bar"; TCCD="$SWARM_ROOT/brains/bar/.claude"
enc="$(printf '%s' "$TCWD" | sed 's![/._]!-!g')"
assert_eq "no session -> --continue dropped, rest kept" "--dangerously-skip-permissions" \
  "$(pds_safe_continue "--continue --dangerously-skip-permissions" "$TCCD" "$TCWD")"
assert_eq "no session, only --continue -> empty" "" "$(pds_safe_continue "--continue" "$TCCD" "$TCWD")"
mkdir -p "$TCCD/projects/$enc"; : > "$TCCD/projects/$enc/sess.jsonl"
assert_eq "real session exists -> --continue kept" "--continue --model x" \
  "$(pds_safe_continue "--continue --model x" "$TCCD" "$TCWD")"
assert_eq "no --continue in flags -> untouched" "--dangerously-skip-permissions" \
  "$(pds_safe_continue "--dangerously-skip-permissions" "$TCCD" "$TCWD")"

finish
