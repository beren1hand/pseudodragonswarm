#!/usr/bin/env bash
# test_mail_remote.sh — cross-machine mail: registry host column, local-bot
# filtering, outbound staging, and the msg-deliver receiving verb.
# Sandbox: a temp SWARM_ROOT + PDS_CONF=/dev/null so env drives everything.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"; REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
export PDS_CONF=/dev/null SWARM_ROOT="$T" SWARM_HOST=lair PDS_PREFIX="$REPO"
. "$REPO/lib/pdlib.sh"; pds_load_config

mkdir -p "$T/state" "$T/brains/personal/local_assistant/inbox" "$T/comms"
printf 'locbot\tassistant\tlocbot\tcore\tbrains/personal/local_assistant\tuniversal\tlair\n' >  "$T/state/bots.tsv"
printf 'farbot\tsysadmin\tfarbot\tcore\t\tuniversal\tcloud\n'                                 >> "$T/state/bots.tsv"
printf 'barebot\tassistant\tbarebot\tcore\t\tuniversal\n'                                     >> "$T/state/bots.tsv"

# --- host column readers ---
assert_eq "pds_bot_host reads col7"          "cloud" "$(pds_bot_host farbot)"
assert_eq "legacy 6-col row has empty host"  ""      "$(pds_bot_host barebot)"
check "matching host is local"               pds_bot_is_local locbot
check "empty host defaults to local"         pds_bot_is_local barebot
not_check "remote host is not local"         pds_bot_is_local farbot

# --- roster filtering: local ops never see remote bots; mail addressing sees all ---
assert_eq "pds_bots returns local bots only" "locbot barebot" "$(pds_bots | tr '\n' ' ' | sed 's/ $//')"
check "pds_bot_known sees remote bots (mail addressing)" pds_bot_known farbot

# --- outbound staging: mail to a remote bot queues under comms/mail-out/<host>/ ---
p="$(pds_msg_write tester farbot "hello cloud" none "" "ping across machines")"
assert_contains "remote mail staged to mail-out/<host>" "$p" "$T/comms/mail-out/cloud/"
check "staged file carries headers" grep -q '^to: farbot$' "$p"
assert_eq "queue subdir is group-writable 2770 (courier must reserve from it)" \
  "2770" "$(stat -c %a "$T/comms/mail-out/cloud")"

# --- local mail unaffected ---
p2="$(pds_msg_write tester locbot "hello local" none "" "same-box note")"
assert_contains "local mail lands in inbox" "$p2" "$T/brains/personal/local_assistant/inbox/"

# --- msg-deliver: the receiving verb (root-only bits skipped when unprivileged) ---
if [ "$(id -u)" = 0 ]; then
  out="$(printf 'from: tester\nto: locbot\nsubject: x\n---\nbody\n' | "$REPO/bin/pds" msg-deliver 2>&1)"
  assert_contains "msg-deliver lands local mail" "$out" "delivered: locbot"
  check "msg-deliver refuses non-local recipient" bash -c \
    "! printf 'from: tester\nto: farbot\nsubject: x\n---\nbody\n' | PDS_CONF=/dev/null SWARM_ROOT='$T' SWARM_HOST=lair '$REPO/bin/pds' msg-deliver >/dev/null 2>&1"
  check "msg-deliver refuses hostile names" bash -c \
    "! printf 'from: tester\nto: ../evil\nsubject: x\n---\nbody\n' | PDS_CONF=/dev/null SWARM_ROOT='$T' SWARM_HOST=lair '$REPO/bin/pds' msg-deliver >/dev/null 2>&1"
else
  skip "msg-deliver root checks" "need root"
fi

finish

# --- msg-outbox: the pull-courier's server side (root, like msg-deliver) ---
if [ "$(id -u)" = 0 ]; then
  mkdir -p "$T/comms/mail-out/lair"
  printf 'from: colonist\nto: locbot\nsubject: pull me\n---\nhello\n' > "$T/comms/mail-out/lair/1-ab__from-colonist.msg"
  assert_eq "outbox list shows host/file" "lair/1-ab__from-colonist.msg" \
    "$(PDS_CONF=/dev/null SWARM_ROOT="$T" SWARM_HOST=lair "$REPO/bin/pds" msg-outbox list | grep '^lair/')"
  assert_contains "outbox get streams the message" \
    "$(PDS_CONF=/dev/null SWARM_ROOT="$T" SWARM_HOST=lair "$REPO/bin/pds" msg-outbox get lair/1-ab__from-colonist.msg)" \
    "subject: pull me"
  check "outbox refuses traversal" bash -c \
    "! PDS_CONF=/dev/null SWARM_ROOT='$T' SWARM_HOST=lair '$REPO/bin/pds' msg-outbox get ../../etc/passwd 2>/dev/null"
  check "outbox refuses dotpaths" bash -c \
    "! PDS_CONF=/dev/null SWARM_ROOT='$T' SWARM_HOST=lair '$REPO/bin/pds' msg-outbox get lair/.sneaky.msg 2>/dev/null"
  out="$(PDS_CONF=/dev/null SWARM_ROOT="$T" SWARM_HOST=lair "$REPO/bin/pds" msg-outbox retire lair/1-ab__from-colonist.msg)"
  assert_contains "outbox retire acks" "$out" "retired:"
  check "retired mail kept (move-don't-delete)" test -f "$T/comms/mail-out/.sent/lair/1-ab__from-colonist.msg"
  assert_eq "outbox list empty after retire" "" \
    "$(PDS_CONF=/dev/null SWARM_ROOT="$T" SWARM_HOST=lair "$REPO/bin/pds" msg-outbox list | grep '^lair/' || true)"
else
  skip "msg-outbox checks" "need root"
fi
