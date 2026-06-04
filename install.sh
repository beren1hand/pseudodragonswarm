#!/usr/bin/env bash
# install.sh — bootstrap Pseudodragon Swarm on a fresh Debian/Ubuntu box. Run as root.
# The first fork is the engine: ollama (free/local) vs claude (best/needs account).
set -euo pipefail
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST=/opt/pseudodragon
[ "$(id -u)" = 0 ] || { echo "run as root (sudo bash install.sh)"; exit 1; }

# --prereqs-only: install the software but create NO swarm/users (cut a base image).
# --wizard:       invoked from ./setup — skip the next-steps tail (setup prints them).
PREREQS_ONLY=0; WIZARD=0
for a in "$@"; do case "$a" in --prereqs-only) PREREQS_ONLY=1;; --wizard) WIZARD=1;; esac; done

echo "== core deps (idempotent — apt skips what's already present) =="
export DEBIAN_FRONTEND=noninteractive
# Don't let a single flaky/expired mirror (clock skew on a fresh box, an offline
# backports repo, etc.) abort the whole install — apt-get install is the real gate.
apt-get update -qq || echo "WARN: apt-get update reported issues — continuing (check clock/network if installs fail below)"
apt-get install -y -qq bash python3 git tmux pass gnupg jq curl rsync mosh openssh-server

# ----------------------------- the first fork: engine choice -----------------
ENGINE="${PDS_ENGINE:-}"
if [ -z "$ENGINE" ]; then
  if [ -t 0 ]; then
    echo; echo "Choose the brain engine for your swarm:"
    echo "  1) ollama  — free, local, private  (great on a powerful box)"
    echo "  2) claude  — Claude Code: best quality, needs an Anthropic account"
    read -rp "Engine [1/2]: " ans
    case "$ans" in 2|claude|c|C) ENGINE=claude;; *) ENGINE=ollama;; esac
  else
    ENGINE=ollama
  fi
fi
echo "== engine: $ENGINE =="

OLLAMA_MODEL="${PDS_OLLAMA_MODEL:-}"
CLAUDE_MODEL="${PDS_CLAUDE_MODEL:-}"

if [ "$ENGINE" = ollama ]; then
  command -v ollama >/dev/null || { echo "installing ollama..."; curl -fsSL https://ollama.com/install.sh | sh; }
  if [ -z "$OLLAMA_MODEL" ]; then
    echo "== sizing a model to this box =="
    OLLAMA_MODEL="$("$SRC/libexec/pds-recommend-model")"
  fi
  echo "== pulling ollama model: $OLLAMA_MODEL =="
  ollama list 2>/dev/null | grep -q "${OLLAMA_MODEL%%:*}" || ollama pull "$OLLAMA_MODEL"
elif [ "$ENGINE" = claude ]; then
  if ! command -v claude >/dev/null 2>&1; then
    echo "== installing Claude Code =="
    curl -fsSL https://claude.ai/install.sh | bash \
      || npm install -g @anthropic-ai/claude-code \
      || echo "WARN: auto-install failed — install Claude Code manually (https://docs.anthropic.com/claude-code)"
  fi
  # The native installer drops claude under $HOME/.local (root-owned, mode 0700),
  # which the per-bot uids can't reach. Relocate the runtime to a world-readable
  # system path so every pds-<bot> can exec it.
  claude_real="$(readlink -f "$(command -v claude 2>/dev/null || true)" 2>/dev/null || true)"
  case "$claude_real" in
    "$HOME"/.local/share/claude/*)
      cp -a "$HOME/.local/share/claude" /usr/local/share/claude
      chmod -R a+rX /usr/local/share/claude
      ln -sf "$(printf '%s' "$claude_real" | sed "s#$HOME/.local/share#/usr/local/share#")" /usr/local/bin/claude
      echo "   relocated claude -> /usr/local (readable by every bot uid)" ;;
  esac
  echo "NOTE: each claude bot authenticates once, into its own per-bot config:"
  echo "      sudo pseudodragon auth <bot>     # opens /login; finish, then exit"
fi

if [ "$PREREQS_ONLY" = 1 ]; then
  echo; echo "Prereqs installed (engine: $ENGINE). No swarm or users created."
  echo "Snapshot this as your base image; later 'sudo bash install.sh' detects these and just configures."
  exit 0
fi

# ----------------------------- install the framework (root-owned, world-readable)
echo "== install framework -> $DEST =="
mkdir -p "$DEST"
rsync -a --delete --no-o --no-g --exclude='.git' "$SRC"/ "$DEST"/
chown -R root:root "$DEST"
chmod -R u=rwX,go=rX "$DEST"
chmod 0755 "$DEST"/bin/* "$DEST"/lib/engine/* "$DEST"/lib/secrets/* "$DEST"/plugins/*/tools/* 2>/dev/null || true
find "$DEST/libexec" -type f -exec chmod 0755 {} + 2>/dev/null || true
ln -sf "$DEST/bin/pseudodragon" /usr/local/bin/pseudodragon

echo "== pseudodragon init =="
ENGINE="$ENGINE" OLLAMA_MODEL="$OLLAMA_MODEL" CLAUDE_MODEL="$CLAUDE_MODEL" \
  SECRETS_BACKEND="${SECRETS_BACKEND:-pass}" BANDED="${BANDED:-0}" "$DEST/bin/pseudodragon" init

if [ "$WIZARD" != 1 ]; then
cat <<EOF

Done (engine: $ENGINE). Next:
  sudo pseudodragon init-defaults     # sysadmin sysassist conductor assistant
  pseudodragon doctor
  pseudodragon say assistant "hello"
  sudo pseudodragon plugin add $DEST/plugins/autophilosophers
  symposium "What is a good life?"
EOF
fi
