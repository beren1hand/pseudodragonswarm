#!/usr/bin/env bash
# test_corpus_gateway_live.sh — end-to-end smoke over the LIVE corpus gateway daemon.
#
# SKIP-BY-DEFAULT: requires the running pds-corpus.service (its unix socket) and an
# engine for embeddings (ollama with bge-m3 reachable). Opt in with:
#     PDS_TEST_LIVE=1 tests/test_corpus_gateway_live.sh
#
# It exercises the real bot path — resolve an ensemble, then ASK over the socket — the
# same loop every corpus bot's search_corpus(...) tool depends on. Critically it runs as
# the INVOKING user (not root): proving an ordinary pseudodragonswarm member can query
# the gateway without ever touching an index file. The pure-logic resolve/fuse unit tests
# live in test_corpus_resolve.py; this is the live counterpart that catches a dead daemon,
# a moved corpora dir, a missing venv, or an embedding backend that fell over.
set -uo pipefail
SHTEST_NAME="corpus-gateway-live"
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/shtest.sh"

# Sangha is the canonical multi-leaf ensemble (9 Buddhist authors) — a good probe because
# it exercises fan-out + fuse, not just a single-author passthrough.
SANGHA_LEAVES="buddha nagarjuna chah nhathanh dogen suzuki zen_canon rikyu dalailama"

if [ "${PDS_TEST_LIVE:-0}" != 1 ]; then
  skip "resolve sangha -> 9 leaves"        "set PDS_TEST_LIVE=1 with the corpus gateway running"
  skip "ask sangha returns grounded hits"  "set PDS_TEST_LIVE=1 with the corpus gateway running"
  finish; exit
fi

PDS="$(command -v pseudodragonswarm || command -v pds || true)"
if [ -z "$PDS" ]; then skip "corpus gateway live" "neither pseudodragonswarm nor pds on PATH"; finish; exit; fi

SOCK="${PDS_CORPUS_SOCK:-/run/pseudodragonswarm/corpus.sock}"
if [ ! -S "$SOCK" ]; then
  skip "resolve sangha -> 9 leaves"        "no gateway socket at $SOCK (is pds-corpus.service up?)"
  skip "ask sangha returns grounded hits"  "no gateway socket at $SOCK"
  finish; exit
fi

# (1) Resolution: the sangha ensemble must expand to exactly its 9 Buddhist leaves.
RESOLVE="$("$PDS" corpus resolve sangha 2>&1)"
assert_contains "resolve sangha names 9 leaf corpora" "$RESOLVE" "9 leaf corpora"
for leaf in $SANGHA_LEAVES; do
  assert_contains "resolve sangha includes $leaf" "$RESOLVE" "$leaf"
done

# (2) Retrieval over the socket (the daemon path bots use): grounded, fused, scored hits.
ASK="$("$PDS" corpus ask sangha "What is the relationship between emptiness and compassion?" --top-k 4 2>&1)"
assert_contains "ask sangha fans out over its corpora" "$ASK" "corpora"
assert_contains "ask sangha returns scored passages"   "$ASK" "(d="

finish
