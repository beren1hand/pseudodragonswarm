#!/usr/bin/env bash
# install.sh — bootstrap Pseudodragon Swarm on a fresh Debian/Ubuntu box. Run as root.
# Installs host deps + the chosen AI engine, deploys the framework, runs `init`.
# Engine is a 3-way choice: ollama (free/local) | claude (best) | codex (OpenAI).
# Heavy commands stream to a logfile; the console shows a clean ✓/✗ status report.
set -uo pipefail
SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DEST=/opt/pseudodragonswarm
[ "$(id -u)" = 0 ] || { echo "run as root (sudo bash install.sh)"; exit 1; }

PREREQS_ONLY=0; WIZARD=0
for a in "$@"; do case "$a" in --prereqs-only) PREREQS_ONLY=1;; --wizard) WIZARD=1;; esac; done

# ---- clean status UX: heavy output → log; console shows · doing / ✓ done / ✗ failed ----
LOG="${PDS_INSTALL_LOG:-$(mktemp /tmp/pds-install.XXXXXX.log)}"
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then G=$'\e[32m'; Y=$'\e[33m'; Rd=$'\e[31m'; D=$'\e[2m'; Z=$'\e[0m'; else G='' Y='' Rd='' D='' Z=''; fi
ok(){ printf '  %s✓%s %s\n' "$G" "$Z" "$*"; }
warn(){ printf '  %s!%s %s\n' "$Y" "$Z" "$*"; }
die(){ printf '  %s✗ %s%s\n' "$Rd" "$*" "$Z" >&2; printf '  %s(details: %s)%s\n' "$D" "$LOG" "$D" >&2; exit 1; }
run(){ # run "label" cmd... — stream to log, show ✓/✗; abort on failure
  local label="$1"; shift
  printf '  %s·%s %s… ' "$D" "$Z" "$label"
  local _t0; _t0=$(date +%s%3N 2>/dev/null || echo 0)
  if "$@" >>"$LOG" 2>&1; then
    [ -n "${PDS_TIMING:-}" ] && printf '%s\t%s\t%s\n' "$_t0" "$(date +%s%3N)" "$label" >> "$PDS_TIMING" 2>/dev/null
    printf '\r  %s✓%s %s\033[K\n' "$G" "$Z" "$label"; else
    printf '\r  %s✗%s %s\033[K\n' "$Rd" "$Z" "$label"; die "step failed: $label"; fi
}
echo "  ${D}detailed install log: $LOG${Z}"

# ---- clock-skew guard: a reverted/old VM clock makes apt reject "not yet valid" metadata ----
yr="$(date -u +%Y)"
if [ "$yr" -lt 2025 ] 2>/dev/null; then
  warn "system clock looks wrong ($(date -u)). apt may reject repo metadata."
  if command -v timedatectl >/dev/null 2>&1; then timedatectl set-ntp true >/dev/null 2>&1 || true; sleep 2; fi
fi

# ---- host package manifest (single source of truth; disclosed by setup's preflight) ----
export DEBIAN_FRONTEND=noninteractive
CORE_PKGS="bash python3 python3-venv git tmux pass gnupg jq curl rsync mosh openssh-server"
ENGINE="${PDS_ENGINE:-}"
if [ -z "$ENGINE" ]; then
  if [ -t 0 ]; then
    echo; echo "Choose the brain engine for your swarm:"
    echo "  1) ollama  — free, local, private  (great on a powerful box)"
    echo "  2) claude  — Claude Code: best quality, needs an Anthropic login"
    echo "  3) codex   — OpenAI Codex CLI: needs a ChatGPT/OpenAI login"
    read -rp "Engine [1/2/3]: " ans
    case "$ans" in 2|claude|c|C) ENGINE=claude;; 3|codex|x|X) ENGINE=codex;; *) ENGINE=ollama;; esac
  else ENGINE=ollama; fi
fi
# claude's npm fallback and codex both need node/npm
NODE_PKGS=""; case "$ENGINE" in claude|codex) NODE_PKGS="nodejs npm";; esac

# host prerequisites: apt keeps the throwaway-VM tuning (eatmydata, lock-timeout,
# no-recommends); any other manager goes through the portable pkg.sh seam (detect +
# install only what's missing — so this doesn't assume apt on Fedora/Arch/etc.).
. "$SRC/lib/pkg.sh" 2>/dev/null || true; pds_detect_os 2>/dev/null || true; pds_detect_pkgmgr 2>/dev/null || true
if [ "${PDS_PKGMGR:-}" = apt-get ]; then
  # keep apt-daily / unattended-upgrades from racing us for the dpkg lock (non-blocking),
  # then let apt WAIT for the lock if held.
  systemctl mask apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service >/dev/null 2>&1 || true
  systemctl kill --kill-who=all apt-daily.service apt-daily-upgrade.service unattended-upgrades.service >/dev/null 2>&1 || true
  APT_OPTS="-o DPkg::Lock::Timeout=180"
  # eatmydata: no-op fsync for THIS build phase only — big win on slow disks; running VM keeps durability.
  EMD=""; apt-get install -y -qq $APT_OPTS eatmydata >/dev/null 2>&1 && EMD=eatmydata
  run "system package index (apt update)" bash -c 'apt-get update -qq || true'
  run "base packages (${CORE_PKGS%% *}, …${NODE_PKGS:+ +node})" $EMD apt-get install -y -qq $APT_OPTS --no-install-recommends $CORE_PKGS $NODE_PKGS
else
  run "host prerequisites (${PDS_PKGMGR:-detected})" pkg_install $CORE_PKGS $NODE_PKGS
fi
for p in $CORE_PKGS; do command -v "${p%% *}" >/dev/null 2>&1 || true; done
echo "  ${D}engine: $ENGINE${Z}"

OLLAMA_MODEL="${PDS_OLLAMA_MODEL:-}"; CLAUDE_MODEL="${PDS_CLAUDE_MODEL:-}"; CODEX_MODEL="${PDS_CODEX_MODEL:-}"

# ---- relocate a privately-installed CLI to /usr/local so every bot uid can exec it ----
# (the native Claude installer drops under root's $HOME/.local, mode 0700 — invisible to pds-<bot>.)
relocate_if_private(){ # relocate_if_private <bin-path>
  local real tree ver; real="$(readlink -f "$1" 2>/dev/null || true)"; [ -n "$real" ] || return 0
  if sudo -u nobody test -r "$real" 2>/dev/null; then return 0; fi   # already world-readable → fine
  tree="${real%%/versions/*}"; ver="versions/${real##*/versions/}"
  [ "$tree" != "$real" ] && [ -d "$tree" ] || return 0
  rm -rf /usr/local/share/claude 2>/dev/null || true
  cp -a "$tree" /usr/local/share/claude && chmod -R a+rX /usr/local/share/claude
  ln -sf "/usr/local/share/claude/$ver" /usr/local/bin/claude
}

case "$ENGINE" in
  ollama)
    command -v ollama >/dev/null 2>&1 || run "installing ollama" bash -c 'curl -fsSL https://ollama.com/install.sh | sh'
    [ -n "$OLLAMA_MODEL" ] || OLLAMA_MODEL="$("$SRC/libexec/pds-recommend-model" 2>/dev/null || echo llama3.2:1b)"
    if ! ollama list 2>/dev/null | grep -q "${OLLAMA_MODEL%%:*}"; then
      run "pulling model $OLLAMA_MODEL (may be multi-GB)" ollama pull "$OLLAMA_MODEL"
    else ok "model $OLLAMA_MODEL present"; fi
    ;;
  claude)
    # find claude even when its install dir isn't on PATH (native installer → ~/.local/bin)
    find_claude(){ command -v claude 2>/dev/null && return 0
      local d; for d in "${HOME:-/root}/.local/bin" /root/.local/bin /usr/local/bin; do [ -x "$d/claude" ] && { echo "$d/claude"; return 0; }; done; return 1; }
    if ! find_claude >/dev/null; then
      run "installing Claude Code" bash -c 'curl -fsSL https://claude.ai/install.sh | bash || npm install -g --no-audit --no-fund --progress=false @anthropic-ai/claude-code'
    fi
    claude_bin="$(find_claude)" || die "Claude Code install failed (see log; manual: https://docs.anthropic.com/claude-code)"
    relocate_if_private "$claude_bin"
    claude_bin="$(find_claude)"   # re-resolve (relocation may have moved it to /usr/local/bin)
    sudo -u nobody env HOME=/tmp "$claude_bin" --version >/dev/null 2>&1 \
      || die "claude installed but not runnable by an unprivileged user — relocation failed"
    ok "Claude Code ready ($("$claude_bin" --version 2>/dev/null | head -1))"
    ;;
  codex)
    if ! command -v codex >/dev/null 2>&1; then
      run "installing Codex CLI (npm -g @openai/codex)" npm install -g --no-audit --no-fund --progress=false @openai/codex
    fi
    command -v codex >/dev/null 2>&1 || die "Codex CLI install failed (see log; manual: npm i -g @openai/codex)"
    # npm -g installs world-readable under the npm prefix; verify a bot uid can exec it.
    sudo -u nobody env HOME=/tmp "$(command -v codex)" --version >/dev/null 2>&1 \
      || die "codex installed but not runnable by an unprivileged user (check npm global prefix perms)"
    ok "Codex CLI ready ($(codex --version 2>/dev/null | head -1))"
    ;;
esac

if [ "$PREREQS_ONLY" = 1 ]; then
  echo; ok "Prereqs installed (engine: $ENGINE). No swarm or users created."
  echo "  Snapshot this as your base image; later 'sudo bash install.sh' detects these and just configures."
  exit 0
fi

# ---- deploy the framework (root-owned, world-readable) + init ----
run "installing framework → $DEST" bash -c '
  mkdir -p "'"$DEST"'"
  rsync -a --delete --no-o --no-g --exclude=.git "'"$SRC"'"/ "'"$DEST"'"/
  chown -R root:root "'"$DEST"'"
  chmod -R u=rwX,go=rX "'"$DEST"'"
  chmod 0755 "'"$DEST"'"/bin/* "'"$DEST"'"/lib/engine/* "'"$DEST"'"/lib/secrets/* "'"$DEST"'"/plugins/*/tools/* 2>/dev/null || true
  find "'"$DEST"'"/libexec -type f -exec chmod 0755 {} + 2>/dev/null || true
  ln -sf "'"$DEST"'"/bin/pds /usr/local/bin/pds; ln -sf "'"$DEST"'"/bin/pds /usr/local/bin/pseudodragonswarm'
run "initializing swarm (pds init)" env \
  ENGINE="$ENGINE" OLLAMA_MODEL="$OLLAMA_MODEL" CLAUDE_MODEL="$CLAUDE_MODEL" CODEX_MODEL="$CODEX_MODEL" \
  SECRETS_BACKEND="${SECRETS_BACKEND:-pass}" BANDED="${BANDED:-0}" "$DEST/bin/pds" init

# corpus gateway (the "know" faculty): corpus user + chromadb/mcp venv + service. Default-on
# so a fresh host gets RAG; set PDS_NO_CORPUS=1 for a minimal box that won't use reading-lists.
if [ "${PDS_NO_CORPUS:-0}" != 1 ]; then
  run "provisioning corpus gateway (chromadb venv + service)" "$DEST/bin/pds" corpus init
fi

if [ "$WIZARD" != 1 ]; then
cat <<EOF

Done (engine: $ENGINE). Next:
  sudo pds init-defaults     # hephaestus + the default roster
  sudo pds doctor
  pds say hephaestus "hello"
EOF
fi
