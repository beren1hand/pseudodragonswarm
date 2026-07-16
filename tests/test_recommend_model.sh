#!/usr/bin/env bash
# test_recommend_model.sh — pds-recommend-model's hardware->model ladder (installer path).
#
# The tool prints ONE Ollama tag on stdout (reasoning to stderr) keyed off the larger of VRAM or
# system RAM. We pin the detected hardware via the PDS_RECMODEL_* test seam and assert every rung
# of the ladder + the "GPU wins over RAM" rule. A wrong pick means a fresh install pulls a model
# the box can't run (or a needlessly tiny one).
set -uo pipefail
SHTEST_NAME="recommend-model"
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(dirname "$HERE")"
. "$HERE/shtest.sh"

TOOL="$REPO/libexec/pds-recommend-model"

# rec MEM VRAM -> stdout model tag (stderr reasoning discarded)
rec(){ PDS_RECMODEL_MEM_GB="$1" PDS_RECMODEL_VRAM_GB="$2" bash "$TOOL" 2>/dev/null; }

assert_eq "128GB -> 70b (top rung)"        "llama3.3:70b" "$(rec 128 0)"
assert_eq "48GB  -> 70b (q4 fits)"         "llama3.3:70b" "$(rec 48 0)"
assert_eq "32GB  -> 32b"                   "qwen2.5:32b"  "$(rec 32 0)"
assert_eq "16GB  -> 14b"                   "qwen2.5:14b"  "$(rec 16 0)"
assert_eq "12GB  -> 8b"                    "llama3.1:8b"  "$(rec 12 0)"
assert_eq "6GB   -> 3b"                    "qwen2.5:3b"   "$(rec 6 0)"
assert_eq "2GB   -> 1b (tiny fallback)"    "llama3.2:1b"  "$(rec 2 0)"

# boundary values (the ladder uses >=)
assert_eq "exactly 64 -> 70b"              "llama3.3:70b" "$(rec 64 0)"
assert_eq "exactly 9  -> 8b"               "llama3.1:8b"  "$(rec 9 0)"
assert_eq "exactly 5  -> 3b"               "qwen2.5:3b"   "$(rec 5 0)"

# a discrete GPU wins over larger RAM (the whole point of the "budget = max" rule)
assert_eq "8GB RAM + 24GB VRAM -> 32b (GPU wins)" "qwen2.5:32b" "$(rec 8 24)"
# ...but a tiny GPU doesn't drag a big-RAM (unified) box down
assert_eq "64GB RAM + 2GB VRAM -> 70b (RAM wins)" "llama3.3:70b" "$(rec 64 2)"

# reasoning goes to stderr, and ONLY the tag to stdout (installer parses stdout)
out="$(rec 16 0)"
assert_eq       "stdout is exactly the tag (no reasoning leak)" "qwen2.5:14b" "$out"
err="$(PDS_RECMODEL_MEM_GB=16 PDS_RECMODEL_VRAM_GB=0 bash "$TOOL" 2>&1 >/dev/null)"
assert_contains "reasoning goes to stderr"                     "$err" "recommend"

finish
