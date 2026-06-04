# ============================================================
# auth --all : ONE login, intelligently shared (the keytab model).
# One OAuth flow lands a master credential under PDS_KEYTAB; we then
# distribute SEALED per-bot copies (mode 600, owned by each bot's
# uid) so no bot can read a peer's credential at rest. A timer
# renews the master + redistributes - the swarm's Kerberos krenew.
# ============================================================
PDS_KEYTAB="${PDS_KEYTAB:-/etc/pseudodragon/keytab}"

_resolve_ccd(){   # -> R_USER R_BRAIN R_HOME R_CCD (same resolution as cmd_auth)
  local bot="$1"
  R_USER="$(awk -F'\t' -v n="$bot" '$1==n{print $3; exit}' "$(pds_registry)")"
  R_USER="${R_USER:-$(pds_user "$bot")}"
  R_BRAIN="$(pds_brain "$bot")"
  if [ "$R_USER" = "$(pds_user "$bot")" ]; then R_HOME="$R_BRAIN"; R_CCD="$R_BRAIN/.claude"
  else R_HOME="$SWARM_ROOT/.shared/$R_USER"; R_CCD="$R_HOME/.claude"; fi
}

_bot_engine(){
  local brain eng; brain="$(pds_brain "$1")"
  eng="$(awk -F= '/^ENGINE=/{print $2; exit}' "$brain/engine.conf" 2>/dev/null)"
  echo "${eng:-$ENGINE}"
}

_distribute_keytab(){   # fan the master cred out to every claude bot, sealed
  local cred="$PDS_KEYTAB/.credentials.json" n=0 b _r user _x
  [ -f "$cred" ] || die "no master credential at $cred (run: pseudodragon auth --all)"
  while IFS=$'\t' read -r b _r user _x; do
    [ -n "$b" ] || continue
    [ "$(_bot_engine "$b")" = claude ] || continue
    _resolve_ccd "$b"
    mkdir -p "$R_CCD"; chmod 700 "$R_CCD"
    install -m 600 -o "$R_USER" -g "$GROUP" "$cred" "$R_CCD/.credentials.json"
    chown "$R_USER:$GROUP" "$R_CCD"
    echo ">> keytab -> $b  ($R_USER:$R_CCD)"; n=$((n+1))
  done < "$(pds_registry)"
  echo ">> $n claude bot(s) keyed from one login."
}

_install_keytab_renew(){
  cat > /usr/local/bin/pds-keytab-renew <<'RENEW'
#!/usr/bin/env bash
# Renew the shared Claude keytab: a one-shot claude call refreshes the master's
# accessToken near expiry; then redistribute the fresh credential to every bot.
# The swarm's krenew. (pds-keytab-renew.timer)
set -e
KT="${PDS_KEYTAB:-/etc/pseudodragon/keytab}"
HOME="$KT" CLAUDE_CONFIG_DIR="$KT/.claude" timeout 90 claude -p "ok" >/dev/null 2>&1 || true
[ -f "$KT/.claude/.credentials.json" ] && install -m 600 "$KT/.claude/.credentials.json" "$KT/.credentials.json"
exec pseudodragon auth --redistribute
RENEW
  chmod 755 /usr/local/bin/pds-keytab-renew
  cat > /etc/systemd/system/pds-keytab-renew.service <<EOF
[Unit]
Description=Renew + redistribute the shared Claude keytab
[Service]
Type=oneshot
Environment=PDS_KEYTAB=$PDS_KEYTAB
ExecStart=/usr/local/bin/pds-keytab-renew
EOF
  cat > /etc/systemd/system/pds-keytab-renew.timer <<'EOF'
[Unit]
Description=Periodic Claude keytab renewal
[Timer]
OnCalendar=*-*-* 00,06,12,18:00:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now pds-keytab-renew.timer >/dev/null 2>&1 || true
  echo ">> renewal timer installed (pds-keytab-renew.timer; every 6h)."
}

cmd_auth_all(){
  pds_need_root auth
  command -v claude >/dev/null 2>&1 || die "claude not installed"
  local mode="all" from=""
  while [ $# -gt 0 ]; do case "$1" in
    --all) mode=all;;
    --redistribute) mode=redistribute;;
    --from) mode=from; from="${2:?--from needs a bot}"; shift;;
  esac; shift; done
  mkdir -p "$PDS_KEYTAB"; chmod 700 "$PDS_KEYTAB"
  local cred="$PDS_KEYTAB/.credentials.json"
  case "$mode" in
    redistribute) _distribute_keytab; return;;
    from)
      _resolve_ccd "$from"
      [ -f "$R_CCD/.credentials.json" ] || die "$from is not authed (auth it first)"
      install -m 600 "$R_CCD/.credentials.json" "$cred";;
    all)
      if [ ! -f "$cred" ]; then
        echo ">> ONE login for the whole swarm. A browser OAuth opens; run /login, finish, exit (Ctrl-D)."
        mkdir -p "$PDS_KEYTAB/.claude"
        HOME="$PDS_KEYTAB" CLAUDE_CONFIG_DIR="$PDS_KEYTAB/.claude" claude || true
        [ -f "$PDS_KEYTAB/.claude/.credentials.json" ] && install -m 600 "$PDS_KEYTAB/.claude/.credentials.json" "$cred"
      fi;;
  esac
  [ -f "$cred" ] || die "login did not complete (no credential captured)"
  chmod 600 "$cred"
  _distribute_keytab
  _install_keytab_renew
  echo ">> one login, whole forge lit. status:  pseudodragon auth-status"
}

