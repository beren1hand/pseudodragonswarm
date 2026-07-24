#!/usr/bin/env bash
#% tool: pdlib.sh
#% what: shared bash library — the contract hub: message format, registry, secrets/engine seams
#% kind: library
#% owner: hephaestus
#% test: tests/test_mail_roundtrip.sh tests/test_registry.sh tests/test_time_prefix.sh
#% stage: blessed
# pdlib.sh — shared library for the pseudodragon CLI + tools. `source` me.
# Pure bash. The contract hub: message format, registry, secrets/engine seams.

PDS_CONF="${PDS_CONF:-/etc/pseudodragonswarm/pds.conf}"
PDS_PREFIX="${PDS_PREFIX:-/opt/pseudodragonswarm}"

pds_load_config() {
  if [ -f "$PDS_CONF" ]; then set -a; . "$PDS_CONF"; set +a; fi
  : "${SWARM_ROOT:=/var/lib/pseudodragonswarm}"
  : "${GROUP:=pseudodragonswarm}"
  : "${USER_PREFIX:=}"
  : "${ENGINE:=ollama}"
  : "${OLLAMA_HOST:=http://127.0.0.1:11434}"
  : "${OLLAMA_MODEL:=llama3.2:1b}"
  : "${CLAUDE_MODEL:=}"
  : "${CLAUDE_CONFIG_DIR:=$SWARM_ROOT/.claude}"
  : "${SECRETS_BACKEND:=pass}"
  : "${PASSWORD_STORE_DIR:=$SWARM_ROOT/secrets/store}"
  : "${GNUPGHOME:=$SWARM_ROOT/secrets/gnupg}"
  : "${POLL_INTERVAL:=2}"
  export SWARM_ROOT GROUP USER_PREFIX ENGINE OLLAMA_HOST OLLAMA_MODEL CLAUDE_MODEL CLAUDE_CONFIG_DIR \
         SECRETS_BACKEND PASSWORD_STORE_DIR GNUPGHOME POLL_INTERVAL PDS_PREFIX
}

pds_is_root(){ [ "$(id -u)" = 0 ]; }
pds_need_root(){ pds_is_root || { echo "pds: '$1' needs root (run with sudo)" >&2; exit 1; }; }

pds_user(){  printf '%s%s\n' "$USER_PREFIX" "$1"; }
# A bot's brain (= its home dir). Default is brains/<name>, but the registry's
# 5th column (home) can relocate it (e.g. brains/sysadmins/hephaestus_artificer)
# so the filesystem can be human-legible while the Unix username stays bare. This
# is the keystone: everything path-wired calls pds_brain, so relocation follows.
pds_brain(){
  local reg home; reg="$SWARM_ROOT/state/bots.tsv"
  if [ -f "$reg" ]; then
    home="$(awk -F'\t' -v n="$1" '$1==n{print $5; exit}' "$reg" 2>/dev/null)"
    if [ -n "$home" ]; then
      case "$home" in /*) printf '%s\n' "$home";; *) printf '%s/%s\n' "$SWARM_ROOT" "$home";; esac
      return
    fi
  fi
  printf '%s/brains/%s\n' "$SWARM_ROOT" "$1"
}
pds_now_iso(){ date -u +%Y-%m-%dT%H:%M:%SZ; }

# pds_humanize_secs <seconds> -> "3d" / "5h" / "12m" / "40s"
pds_humanize_secs(){ local s="${1:-0}"
  if   [ "$s" -ge 86400 ]; then echo "$((s/86400))d"
  elif [ "$s" -ge 3600 ];  then echo "$((s/3600))h"
  elif [ "$s" -ge 60 ];    then echo "$((s/60))m"
  else echo "${s}s"; fi; }

# pds_time_prefix <bot> -> "[time: Thu 2026-07-24 15:04 EDT · last active 6h ago] "
# Real-world time orientation for a TIME-INITIATED turn (Steve, 2026-07-24). A bot that
# only wakes for scheduled tasks loses the wall clock — Poppins kept talking as if it were
# still the moment she was last active (thought Nick was asleep on a different day). So every
# scheduled/injected turn is prefixed with the current LOCAL time AND how long since the bot
# was last active (newest session-jsonl mtime = its last turn). Trailing space included so it
# prepends cleanly. Local time (not UTC) — it's for orientation, and bots serve humans in a tz.
pds_time_prefix(){
  local bot="$1" brain newest now
  now="$(date '+%a %Y-%m-%d %H:%M %Z')"
  brain="$(pds_brain "$bot")"
  newest="$(ls -t "$brain"/.claude/projects/*/*.jsonl 2>/dev/null | head -1)"
  if [ -n "$newest" ] && [ -f "$newest" ]; then
    printf '[time: %s · last active %s ago] ' "$now" \
      "$(pds_humanize_secs "$(( $(date +%s) - $(stat -c %Y "$newest" 2>/dev/null || echo 0) ))")"
  else
    printf '[time: %s] ' "$now"
  fi
}

# Shared tmux config for attachable bot sessions (mouse + tab-title). One source
# of truth for every launcher: pass `tmux -f "$(pds_tmux_conf)"` at session create.
# Needed because supervised bots run HOME=brain, so tmux never reads the per-user
# ~/.tmux.conf. Launchers guard on the file existing (missing -> plain tmux).
pds_tmux_conf(){ printf '%s/share/pds-session.tmux.conf\n' "$PDS_PREFIX"; }

# pds_msg_write <from> <to> <subject> <reply_to> <thread> <body>  -> prints path
# Cross-machine (charter ruling 3): when the recipient's registry host (col7) is
# another machine, the SAME message file is staged to comms/mail-out/<host>/ and
# the courier (pds-mail-courier, a timer) carries it over SSH. Mail is async by
# definition — a down host just means the queue holds it. Files either way.
pds_msg_write(){
  local from="$1" to="$2" subj="$3" rto="${4:-none}" thread="${5:-}" body="$6" destdir
  local rhost; rhost="$(pds_bot_host "$to")"
  if [ -n "$rhost" ] && [ "$rhost" != "-" ] && [ "$rhost" != "$(pds_local_host)" ]; then
    destdir="$SWARM_ROOT/comms/mail-out/$rhost"
    # group-writable (2770): any bot stages here, and the COURIER (a different
    # uid) must be able to reserve files out of it — the sender's umask must not
    # decide that.
    [ -d "$destdir" ] || { mkdir -p "$destdir" 2>/dev/null; chmod 2770 "$destdir" 2>/dev/null; } || true
  else
    case "$to" in
      nexus|swarm) destdir="$SWARM_ROOT/comms/nexus/inbox" ;;
      *)            destdir="$(pds_brain "$to")/inbox" ;;
    esac
  fi
  # The mail slot (2026-07-19): a CONFINED sender can't see or write the recipient's
  # inbox (brains are tmpfs'd out of its sandbox) — fall back to the postmaster:
  # SMTP submit on lo:25; postfix's delivery agent crosses the wall into
  # ~recipient/Maildir. Local recipients only (cross-machine mail stays with the
  # courier). Bots should ALWAYS be able to bmail — this is the door that guarantees it.
  if [ ! -d "$destdir" ] || [ ! -w "$destdir" ]; then
    local ruser
    if pds_bot_is_local "$to" && ruser="$(pds_bot_user "$to")" \
       && id -u "$ruser" >/dev/null 2>&1 \
       && printf '%s\n' "$body" | "$PDS_PREFIX/libexec/pds-msg-smtp" \
            --from "$from" --to-user "$ruser" --to-bot "$to" \
            --subject "$subj" --thread "$thread" --reply-to "$rto"; then
      echo "postmaster:$ruser@localhost"
      return 0
    fi
    echo "pds_msg_write: no inbox for '$to' ($destdir) and no postmaster route" >&2; return 1
  fi
  local ts rand fn tmp
  ts=$(date +%s); rand=$(od -An -N3 -tx1 /dev/urandom | tr -d ' \n')
  fn="${ts}-${rand}__from-${from}.msg"; tmp="$destdir/.tmp.$fn"
  {
    printf 'from: %s\n' "$from";    printf 'to: %s\n' "$to"
    printf 'subject: %s\n' "$subj"; printf 'thread: %s\n' "$thread"
    printf 'reply_to: %s\n' "$rto"; printf 'date: %s\n' "$(pds_now_iso)"
    printf -- '---\n';              printf '%s\n' "$body"
  } > "$tmp"
  mv -f "$tmp" "$destdir/$fn"
  printf '%s\n' "$destdir/$fn"
}

# registry: name<TAB>role<TAB>user<TAB>plugin<TAB>home
# home (col5, optional): relative path under SWARM_ROOT to the bot's brain. Empty
# = the default brains/<name>. Set by `pds relocate-brain`; read by pds_brain.
pds_registry(){ printf '%s/state/bots.tsv\n' "$SWARM_ROOT"; }
# is <name> a registered bot? (col1 of the registry)
pds_is_bot(){ awk -F'\t' -v n="$1" '$1==n{f=1} END{exit !f}' "$(pds_registry)" 2>/dev/null; }
# the YYYY-MM bucket a message belongs to: its OWN send time (epoch prefix of the
# filename <epoch>-<hex>__from-…), falling back to mtime. Archives group by when a
# message was sent, so a month's traffic lands together instead of one flat heap.
pds_msg_month(){ local ep; ep="$(basename "$1")"; ep="${ep%%-*}"
  case "$ep" in ''|*[!0-9]*) ep="$(stat -c %Y "$1" 2>/dev/null)";; esac
  date -u -d "@${ep:-0}" +%Y-%m 2>/dev/null || date -u +%Y-%m; }
# short relative age of a message from its epoch prefix (e.g. 3d, 5h, 12m)
pds_msg_age(){ local ep; ep="$(basename "$1")"; ep="${ep%%-*}"
  case "$ep" in ''|*[!0-9]*) ep="$(stat -c %Y "$1" 2>/dev/null)";; esac
  local s=$(( $(date +%s) - ${ep:-0} ))
  if   [ "$s" -ge 86400 ]; then echo "$((s/86400))d"
  elif [ "$s" -ge 3600 ];  then echo "$((s/3600))h"
  else echo "$((s/60))m"; fi; }
# registry row: name<TAB>role<TAB>user<TAB>plugin<TAB>home<TAB>mind
#   mind = universal | threaded | episodic  — the SCOPE of the bot's continuous self:
#     universal = one mind for the whole system (artificers, Jane);
#     threaded  = one mind per project (a session per project, persistent — sangha-per-paper);
#     episodic  = no persistent thread (fresh each conversation).
#   It drives launch behavior (singleton vs per-project instance vs fresh) — see cmd_attach.
# Auto-commit the registry after every write — the roster is TRUTH and truth gets
# version control (a state/ mini-repo tracks bots.tsv only; see its .gitignore).
# Best-effort: a missing repo or git never blocks a registry write.
pds_registry_commit(){
  local d; d="$(dirname "$(pds_registry)")"
  [ -d "$d/.git" ] || return 0
  git -C "$d" -c user.name=pds -c user.email=pds@localhost -c safe.directory="$d" add \
    bots.tsv projects.tsv >/dev/null 2>&1 || true
  git -C "$d" -c user.name=pds -c user.email=pds@localhost -c safe.directory="$d" \
    commit -qm "${1:-registry update}" -- bots.tsv projects.tsv >/dev/null 2>&1 || true
}

pds_register_bot(){
  local reg tmp home mind; reg="$(pds_registry)"; mkdir -p "$(dirname "$reg")"; touch "$reg"
  # Preserve an existing relocated home (col5) AND mind (col6) when the caller passes none, so
  # re-registration (idempotent new-bot, re-scaffold, sweeps) never silently un-relocates a bot
  # or resets its declared mind. To CHANGE either, pass the arg explicitly (or pds_set_bot_*).
  home="${5:-}"
  [ -n "$home" ] || home="$(awk -F'\t' -v n="$1" '$1==n{print $5; exit}' "$reg" 2>/dev/null)"
  mind="${6:-}"
  [ -n "$mind" ] || mind="$(awk -F'\t' -v n="$1" '$1==n{print $6; exit}' "$reg" 2>/dev/null)"
  [ -n "$mind" ] || mind=universal                 # safe default: never auto-clones per project
  # host (col7): preserved on re-registration like home/mind; empty = this machine.
  local host; host="${7:-}"
  [ -n "$host" ] || host="$(awk -F'\t' -v n="$1" '$1==n{print $7; exit}' "$reg" 2>/dev/null)"
  tmp="$(mktemp "$(dirname "$reg")/.bots.XXXXXX")"
  awk -F'\t' -v n="$1" '$1!=n' "$reg" > "$tmp" 2>/dev/null || true
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$3" "${4:-core}" "$home" "$mind" "$host" >> "$tmp"
  chmod 0644 "$tmp"; mv -f "$tmp" "$reg"
  pds_registry_commit "register $1"
}
# Set/replace a bot's home (col5). Leaves every other row byte-identical.
pds_set_bot_home(){
  local reg tmp; reg="$(pds_registry)"; [ -f "$reg" ] || return 1
  tmp="$(mktemp "$(dirname "$reg")/.bots.XXXXXX")"
  awk -F'\t' -v OFS='\t' -v n="$1" -v h="$2" '$1==n{$5=h} {print}' "$reg" > "$tmp"
  chmod 0644 "$tmp"; mv -f "$tmp" "$reg"
  pds_registry_commit "relocate $1 -> $2"
}
# Read/set a bot's declared mind (col6). Reader defaults to 'universal' for a legacy row that
# predates the column (the conservative behavior — a singleton, never a surprise per-project clone).
pds_bot_mind(){ local reg m; reg="$(pds_registry)"; m="$(awk -F'\t' -v n="$1" '$1==n{print $6; exit}' "$reg" 2>/dev/null)"; printf '%s' "${m:-universal}"; }
pds_set_bot_mind(){
  local reg tmp; reg="$(pds_registry)"; [ -f "$reg" ] || return 1
  tmp="$(mktemp "$(dirname "$reg")/.bots.XXXXXX")"
  awk -F'\t' -v OFS='\t' -v n="$1" -v m="$2" '$1==n{$5=$5; $6=m} {print}' "$reg" > "$tmp"
  chmod 0644 "$tmp"; mv -f "$tmp" "$reg"
  pds_registry_commit "mind $1 -> $2"
}
# host (col7, optional): which machine the bot lives on ('lair', 'cloud', …).
# Empty/'-' = this machine. The LOCAL machine's own name is SWARM_HOST in pds.conf;
# hosts.tsv (/etc/pseudodragonswarm/hosts.tsv: host<TAB>ssh-destination) gives the
# courier its route. pds_bots deliberately returns LOCAL bots only — every existing
# consumer (doctor, auth loops, launchers) is a local operation; use pds_bots_all
# for the global roster (mail addressing, pds bots display).
pds_local_host(){ printf '%s' "${SWARM_HOST:-}"; }
pds_bot_host(){ local reg h; reg="$(pds_registry)"; h="$(awk -F'\t' -v n="$1" '$1==n{print $7; exit}' "$reg" 2>/dev/null)"; printf '%s' "$h"; }
pds_bot_is_local(){ local h; h="$(pds_bot_host "$1")"; [ -z "$h" ] || [ "$h" = "-" ] || [ "$h" = "$(pds_local_host)" ]; }
pds_bots_all(){ local reg; reg="$(pds_registry)"; [ -f "$reg" ] && cut -f1 "$reg" | sed '/^$/d' || true; }
pds_bots(){ local b; for b in $(pds_bots_all); do pds_bot_is_local "$b" && printf '%s\n' "$b"; done; }
pds_bot_role(){ local reg; reg="$(pds_registry)"; [ -f "$reg" ] && awk -F'\t' -v n="$1" '$1==n{print $2; exit}' "$reg"; }
pds_bot_known(){ local b; for b in $(pds_bots_all); do [ "$b" = "$1" ] && return 0; done; return 1; }

# --- uptime + the always-up roster (bots that stay live: artificers + Jane) ---
# State is resumable (wake=resume), so aliveness is EARNED, not default: only the
# always-up set holds an interactive session; everyone else sleeps and is woken on
# demand. The reaper sleeps idle non-roster INTERACTIVE sessions (never the light
# telegram pollers). Dreaming is a reward for sustained uptime, not a rude wake.
pds_always_up_file(){ printf '%s/state/always-up\n' "$SWARM_ROOT"; }
pds_is_always_up(){ local f; f="$(pds_always_up_file)"; [ -f "$f" ] && grep -qxF "$1" "$f"; }
pds_bot_user(){ local u; u="$(awk -F'\t' -v n="$1" '$1==n{print $3; exit}' "$(pds_registry)" 2>/dev/null)"; printf '%s' "${u:-$1}"; }
# session_created epoch (0 if no live session), and whether a client is attached.
pds_session_created(){ local b="$1" u; u="$(pds_bot_user "$b")"
  sudo -n -u "$u" tmux -L "pds-$b" display -p -t "$b" '#{session_created}' 2>/dev/null || true; }
pds_session_attached(){ local b="$1" u; u="$(pds_bot_user "$b")"
  sudo -n -u "$u" tmux -L "pds-$b" display -p -t "$b" '#{session_attached}' 2>/dev/null || true; }
pds_is_live(){ local b="$1" u; u="$(pds_bot_user "$b")"
  sudo -n -u "$u" tmux -L "pds-$b" has-session -t "$b" 2>/dev/null; }

# --- projects registry (state/projects.tsv): name<TAB>host<TAB>group<TAB>personas ---
# A project is host-pinned: its tree (projects/<name>), git, group and desks live on ONE
# machine. `host` empty/'-' = this machine. `personas` = comma-list of who has a desk.
# Same shape + git-tracking as bots.tsv, so both ride the one synced registry.
pds_projects_registry(){ printf '%s/state/projects.tsv\n' "$SWARM_ROOT"; }
pds_project_known(){ awk -F'\t' -v n="$1" '$1==n{f=1} END{exit !f}' "$(pds_projects_registry)" 2>/dev/null; }
pds_project_host(){ awk -F'\t' -v n="$1" '$1==n{print $2; exit}' "$(pds_projects_registry)" 2>/dev/null; }
pds_project_is_local(){ local h; h="$(pds_project_host "$1")"; [ -z "$h" ] || [ "$h" = "-" ] || [ "$h" = "$(pds_local_host)" ]; }
pds_projects_all(){ local r; r="$(pds_projects_registry)"; [ -f "$r" ] && sed '/^#/d;/^$/d' "$r" | cut -f1 || true; }
# register/update a project row (idempotent by name); then git-commit the registry
pds_register_project(){ # name host group personas
  local reg tmp; reg="$(pds_projects_registry)"; mkdir -p "$(dirname "$reg")"; touch "$reg"
  tmp="$(mktemp)"; awk -F'\t' -v n="$1" '$1!=n' "$reg" > "$tmp"
  printf '%s\t%s\t%s\t%s\n' "$1" "${2:-}" "${3:-}" "${4:-}" >> "$tmp"
  sort -o "$tmp" "$tmp"; mv -f "$tmp" "$reg"
  pds_registry_commit "project $1 -> host ${2:-local}"
}

# read one KEY=VALUE from a bot's engine.conf-style file (trailing # comment + ws trimmed).
pds_conf_get(){ awk -F= -v k="$2" '$1==k{sub(/^[^=]*=/,"");sub(/[[:space:]]*#.*$/,"");gsub(/^[[:space:]]+|[[:space:]]+$/,"");print;exit}' "$1" 2>/dev/null; }

# pds_desk <persona> <project> — the INSTANCE DESK: a persona's RW workspace ON one project.
# The shared mind stays in the persona's home (pds_brain — canon/mindmap/memory/cred); the desk
# is the project-local cwd. A persona instanced on a project = its user pointed here. See
# persona-instance-model. (No new Unix user — instances reuse the persona's one login.)
pds_desk(){ printf '%s/projects/%s/.bots/%s\n' "${SWARM_ROOT%/}" "$2" "$1"; }
# pds_host_dest <host> — the SSH destination for a peer host from hosts.tsv (empty if unknown/self).
pds_host_dest(){ local h; [ "$1" = "$(pds_local_host)" ] && return 0
  h="$(awk -F'\t' -v n="$1" '$1==n{print $2; exit}' /etc/pseudodragonswarm/hosts.tsv 2>/dev/null)"; printf '%s' "$h"; }
pds_host_known(){ [ "$1" = "$(pds_local_host)" ] && return 0
  awk -F'\t' -v n="$1" '$1==n{f=1} END{exit !f}' /etc/pseudodragonswarm/hosts.tsv 2>/dev/null; }
# pds_peer_ssh <dest> <cmd…> — run a command on a peer over SSH AS the peer-SSH identity (the
# user that holds the keys + known_hosts — same one the mail courier uses). A root-context caller
# (project new, needs root locally) would otherwise SSH as root, which has no cloud creds.
pds_peer_ssh(){ local dest="$1"; shift; local u="${PDS_PEER_SSH_USER:-hephaestus}"
  if [ "$(id -un)" = "$u" ]; then ssh -o BatchMode=yes -o ConnectTimeout=15 "$dest" "$@"
  else sudo -u "$u" ssh -o BatchMode=yes -o ConnectTimeout=15 "$dest" "$@"; fi; }

# pds_project_from_cwd — if the current directory is anywhere inside a project tree, echo the
# project name (the FIRST component under projects/, so any depth resolves to the one project).
# Empty otherwise. Resolves by DEVICE:INODE, not by string-matching the path: `~/pseudodragonswarm`
# is a BIND MOUNT of `$SWARM_ROOT` (same inode, different path) and `pwd -P` does NOT resolve bind
# mounts, so a string compare against $SWARM_ROOT/projects silently misses (a shared-account bot
# hit this from a bind-mounted path). Instead, walk up from cwd until a dir whose PARENT is the real
# projects/ dir (same dev:inode) — works through the bind mount, symlinks, and the real path alike.
pds_project_from_cwd(){
  local d parent want pid
  d="$(pwd -P 2>/dev/null)" || return 0
  want="$(stat -c '%d:%i' "${SWARM_ROOT%/}/projects" 2>/dev/null)" || return 0
  [ -n "$want" ] || return 0
  while [ -n "$d" ] && [ "$d" != "/" ]; do
    parent="${d%/*}"; [ -z "$parent" ] && parent="/"
    pid="$(stat -c '%d:%i' "$parent" 2>/dev/null)"
    if [ -n "$pid" ] && [ "$pid" = "$want" ]; then printf '%s' "${d##*/}"; return 0; fi
    d="$parent"
  done
}

# pds_launch_flags <bot> — the SINGLE source of truth for a Claude bot's launch flags,
# used by BOTH launch paths (the supervisor pds-remote-run AND on-demand cmd_remote/attach)
# so they can never diverge. Reads per-bot "default state" from <brain>/engine.conf:
#   CLAUDE_MODEL=<alias|id> -> --model   (empty = account default)
#   PERMS=skip|profile|auto  -> skip = --dangerously-skip-permissions; profile = rely on
#                              settings.json; auto/empty = skip iff role is a full-power tier
#   CONTINUE=1|0       -> 1 (default) = --continue; 0 = fresh each open (on-demand bots)
#   SESSION=<id>       -> --resume <id> (a pinned main session; overrides --continue)
# The anvil leash marker overrides everything (relaunch the SAME session, leashed).
# (Note: there is no Claude CLI flag for "effort" — that lives in settings.json, not here.)
pds_launch_flags(){
  local bot="$1" brain role conf out="" MODEL PERMS CONTINUE SESSION
  brain="$(pds_brain "$bot")"; role="$(pds_bot_role "$bot")"; conf="$brain/engine.conf"
  # anvil leash: stateful override, always wins (see pds-anvil)
  local adir="${SWARM_ROOT:-/var/lib/pseudodragonswarm}/state/anvil"
  if [ -f "$adir/$bot.restrict" ]; then
    if [ -f "$adir/restricted.settings.json" ]; then echo "--continue --permission-mode dontAsk --settings $adir/restricted.settings.json"
    else echo "--continue --permission-mode plan"; fi   # fail SAFE: marker but no leash file
    return
  fi
  MODEL="$(pds_conf_get "$conf" CLAUDE_MODEL)"; PERMS="$(pds_conf_get "$conf" PERMS)"
  CONTINUE="$(pds_conf_get "$conf" CONTINUE)"; SESSION="$(pds_conf_get "$conf" SESSION)"
  # session continuity: a pinned session id beats --continue ("most recent"); CONTINUE=0 = fresh
  if [ -n "$SESSION" ]; then out="--resume $SESSION"
  elif [ "${CONTINUE:-1}" != 0 ]; then out="--continue"; fi
  # permissions: full-power tiers bypass (their Unix user IS the sandbox); others use settings.json
  case "${PERMS:-auto}" in
    skip)        out="$out --dangerously-skip-permissions";;
    profile)     ;;
    auto|*)      [ "$role" = sysadmin ] && out="$out --dangerously-skip-permissions";;
  esac
  [ -n "$MODEL" ] && out="$out --model $MODEL"
  echo "$out"
}

# pds_safe_continue <flags> <claude_config_dir> <cwd> — return <flags> but STRIP `--continue` if
# claude has NO real conversation for <cwd>. THE universal guard against the recurring "session
# dies on launch" bug: interactive `claude --continue` with nothing to resume ERRORS ("No
# conversation found to continue") and the tmux session dies. A fresh launch ALWAYS works, so when
# in doubt we drop --continue (fresh) — never die. Source of truth is claude's own session store
# (`<ccd>/projects/<encoded-cwd>/*.jsonl`), NOT a marker file that can lie. Encoding: claude maps the
# absolute cwd to a dir name by turning `/`, `.`, `_` into `-` (verified against live session dirs).
pds_safe_continue(){
  local flags="$1" ccd="$2" cwd="$3" enc
  case " $flags " in *" --continue "*) ;; *) printf '%s' "$flags"; return 0;; esac   # nothing to guard
  enc="$(printf '%s' "$cwd" | sed 's![/._]!-!g')"
  if ls "$ccd/projects/$enc/"*.jsonl >/dev/null 2>&1; then
    printf '%s' "$flags"                                   # a real conversation exists -> keep --continue
  else
    printf '%s' "$flags" | sed -E 's/(^| )--continue( |$)/\1/g; s/  +/ /g; s/^ +| +$//g'
  fi
}

# pds_ensure_claude_install <user> <home> [ccd] — give a claude bot its OWN self-updating
# install at <home>/.local/bin/claude. The system-wide /usr/local/bin/claude is only the
# bootstrap; without a per-user copy, `claude` /doctor nags ("claude at ~/.local/bin/claude
# missing or broken") on every launch and the bot can't self-update off the root-owned global
# binary. Idempotent (skips if present) and non-fatal (the bot still runs off the global binary
# if this can't complete — e.g. host offline at creation). Called by new-bot and auth.
pds_ensure_claude_install(){
  local user="$1" home="$2" ccd="${3:-}"
  [ -n "$ccd" ] || ccd="$home/.claude"                   # default ccd AFTER home is in scope (set -u safe)
  [ -n "$user" ] && [ -n "$home" ] || return 0
  [ -e "$home/.local/bin/claude" ] && return 0           # already has its own install
  command -v claude >/dev/null 2>&1 || return 0          # no bootstrap binary -> nothing to do
  echo ">> per-user claude install for $user (~/.local/bin/claude)…"
  if sudo -u "$user" env HOME="$home" CLAUDE_CONFIG_DIR="$ccd" claude install >/dev/null 2>&1; then
    echo ">> per-user claude installed for $user"
  else
    echo ">> WARN: per-user 'claude install' for $user failed — runs off the global binary; rerun: sudo pds auth $user"
  fi
}

# The anvil leash: a bot is "leashed" while its restrict marker is present (its
# remote-control session runs/relaunches in dontAsk talk+edit-comms/todo-only mode).
# True iff the marker exists. Lets attach/recovery offer to clear a stranded leash
# (e.g. an anvil that crashed before restoring) so no bot stays boxed in.
pds_leash_marker(){ printf '%s/state/anvil/%s.restrict\n' "$SWARM_ROOT" "$1"; }
pds_is_leashed(){ [ -f "$(pds_leash_marker "$1")" ]; }

pds_log(){ local bot="$1"; shift; printf '%s %s\n' "$(pds_now_iso)" "$*" >> "$(pds_brain "$bot")/bot.log" 2>/dev/null || true; }

# secrets seam
secret_get(){ . "$PDS_PREFIX/lib/secrets/$SECRETS_BACKEND"; _secret_get "$@"; }
secret_set(){ . "$PDS_PREFIX/lib/secrets/$SECRETS_BACKEND"; _secret_set "$@"; }

# engine seam (bash callers): <system> <prompt> -> reply on stdout
engine_generate(){
  python3 -c 'import json,sys; sys.stdout.write(json.dumps({"system":sys.argv[1],"prompt":sys.argv[2]}))' "$1" "$2" \
    | "$PDS_PREFIX/lib/engine/$ENGINE"
}
