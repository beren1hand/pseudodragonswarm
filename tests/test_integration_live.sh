#!/usr/bin/env bash
# test_integration_live.sh — end-to-end smoke over the LIVE services.
# SKIP-BY-DEFAULT: requires an installed, running swarm (pds-router + at least one
# pds-bot@ service) and an engine (ollama reachable, or claude authed). Opt in with:
#     PDS_TEST_LIVE=1 tests/test_integration_live.sh
# It exercises the real deliver+capture path: `pseudodragon say <bot> "ping"` must
# write a comms/responses/<id>.reply that we read back — the same loop pds-forge and
# the CLI depend on. Also smoke-tests router classification of an undirected message.
set -uo pipefail
SHTEST_NAME="integration-live"
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/shtest.sh"

if [ "${PDS_TEST_LIVE:-0}" != 1 ]; then
  skip "say round-trip (deliver+capture)" "set PDS_TEST_LIVE=1 with a running swarm"
  skip "router classifies an undirected message" "set PDS_TEST_LIVE=1 with a running swarm"
  skip "doctor is green" "set PDS_TEST_LIVE=1 with a running swarm"
  finish; exit
fi

command -v pseudodragon >/dev/null 2>&1 || { skip "live tests" "pseudodragon not on PATH"; finish; exit; }

# Pick the first registered bot as the target.
BOT="$(pseudodragon bots 2>/dev/null | awk 'NR>1 && $1!="(router)"{print $1; exit}')"
if [ -z "$BOT" ]; then skip "say round-trip" "no bots registered"; finish; exit; fi

REPLY="$(pseudodragon say "$BOT" "reply with the single word: pong" 2>/dev/null)"
assert_contains "say returned a non-empty reply from $BOT" "$REPLY" "---"

# Undirected mail -> router should deliver it somewhere (router.log records a route).
SWARM_ROOT="$(awk -F= '/^SWARM_ROOT=/{print $2}' /etc/pseudodragon/pseudodragon.conf 2>/dev/null)"
SWARM_ROOT="${SWARM_ROOT:-/srv/pseudodragon}"
pseudodragon msg --from cli --to router --subject probe "who handles backups?" >/dev/null 2>&1 || true
sleep 3
if [ -f "$SWARM_ROOT/comms/transcripts/router.log" ]; then
  TAIL="$(tail -n 20 "$SWARM_ROOT/comms/transcripts/router.log")"
  assert_contains "router logged a routing decision" "$TAIL" "routed"
else
  skip "router classification" "no router.log at $SWARM_ROOT"
fi

check "doctor exits green" pseudodragon doctor
finish
