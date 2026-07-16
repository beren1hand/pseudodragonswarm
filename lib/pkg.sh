#!/usr/bin/env bash
#% tool: pkg.sh
#% what: portable host-detection + package-install seam shared by preflight disclosure and the installer
#% kind: library
#% owner: hephaestus
#% test: tests/test-pkg.sh
#% stage: blessed
# pkg.sh — portable host detection + package-install seam. `source` me.
# Mirrors the lib/secrets/<backend> + lib/engine/<engine> idiom: ONE place that both the
# disclosure (pds-preflight) and the installer (install.sh, pds-vm-provision) read from,
# so what's promised at the consent gate is exactly what runs. Assumes as little as
# possible about the host OS — detect, don't assume apt.

# Detect OS family -> PDS_OS_ID, PDS_OS_LIKE  (Linux distros + macOS).
pds_detect_os(){
  PDS_OS_ID=""; PDS_OS_LIKE=""; PDS_KERNEL="$(uname -s 2>/dev/null || echo unknown)"
  if [ "$PDS_KERNEL" = Darwin ]; then PDS_OS_ID=macos; PDS_OS_LIKE=darwin; return 0; fi
  if [ -r /etc/os-release ]; then . /etc/os-release; PDS_OS_ID="${ID:-}"; PDS_OS_LIKE="${ID_LIKE:-}"; fi
  [ -n "$PDS_OS_ID" ] || { [ -f /etc/alpine-release ] && PDS_OS_ID=alpine; }
  [ -n "$PDS_OS_ID" ] || { [ -f /etc/arch-release ]   && PDS_OS_ID=arch; }
  [ -n "$PDS_OS_ID" ] || { [ -f /etc/redhat-release ] && PDS_OS_ID=rhel; }
  return 0
}

# Detect the package manager -> PDS_PKGMGR  (probe binaries in priority order).
# apt-get before apt (stable CLI); dnf before yum (dnf is yum's successor).
pds_detect_pkgmgr(){
  PDS_PKGMGR=""; local m
  for m in apt-get dnf yum pacman zypper apk brew; do
    command -v "$m" >/dev/null 2>&1 && { PDS_PKGMGR="$m"; break; }
  done
  return 0
}

# logical prereq -> the BINARY to probe for presence (package name != binary name)
_pkg_bin(){ case "$1" in openssh-server) echo sshd;; nodejs) echo node;; gnupg) echo gpg;; *) echo "$1";; esac; }

# logical prereq -> real package name for PDS_PKGMGR  ("" = skip; bundled/built-in)
_pkg_name(){ local p="$1"
  case "${PDS_PKGMGR:-}" in
    dnf|yum)  case "$p" in gnupg) echo gnupg2;; *) echo "$p";; esac;;
    pacman)   case "$p" in python3) echo python;; openssh-server) echo openssh;; *) echo "$p";; esac;;
    zypper)   case "$p" in gnupg) echo gpg2;; pass) echo password-store;; *) echo "$p";; esac;;
    apk)      case "$p" in openssh-server) echo openssh;; *) echo "$p";; esac;;
    brew)     case "$p" in openssh-server|python3|npm) echo "";; nodejs) echo node;; *) echo "$p";; esac;;
    *)        echo "$p";;   # apt + fallback: logical == real
  esac; }

# which of the given logical prereqs are MISSING (their binary not found)
pds_pkg_missing(){ local p out=""; for p in "$@"; do command -v "$(_pkg_bin "$p")" >/dev/null 2>&1 || out="$out $p"; done; echo "${out# }"; }

_pkg_names(){ local p n out=""; for p in "$@"; do n="$(_pkg_name "$p")"; [ -n "$n" ] && out="$out $n"; done; echo "${out# }"; }

# the libvirt/KVM stack packages for the VM path, per manager ("" = not a libvirt host)
pds_virt_pkgs(){
  case "${PDS_PKGMGR:-}" in
    apt-get) echo "qemu-kvm libvirt-daemon-system libvirt-clients virtinst cloud-image-utils";;
    dnf|yum) echo "qemu-kvm libvirt virt-install cloud-utils";;
    pacman)  echo "qemu-full libvirt virt-install dnsmasq cloud-image-utils";;
    zypper)  echo "qemu-kvm libvirt virt-install cloud-image-utils";;
    *)       echo "";;
  esac
}

# echoable preview of the install command for the MISSING prereqs (or guidance if no mgr)
pkg_cmd_preview(){
  local miss; miss="$(pds_pkg_missing "$@")"
  [ -n "$miss" ] || { echo ""; return 0; }
  [ -n "${PDS_PKGMGR:-}" ] || { echo "(no supported package manager — please pre-install: $miss)"; return 0; }
  local names; names="$(_pkg_names $miss)"; [ -n "$names" ] || { echo ""; return 0; }
  local s=""; { [ "$(id -u)" != 0 ] && [ "$PDS_PKGMGR" != brew ]; } && s="sudo "
  case "$PDS_PKGMGR" in
    apt-get) echo "${s}apt-get install -y $names";;
    dnf)     echo "${s}dnf install -y $names";;
    yum)     echo "${s}yum install -y $names";;
    pacman)  echo "${s}pacman -S --needed --noconfirm $names";;
    zypper)  echo "${s}zypper --non-interactive install $names";;
    apk)     echo "${s}apk add $names";;
    brew)    echo "brew install $names";;
  esac
}

# run a privileged command (root as-is, else sudo; brew is special-cased by caller)
_pkg_sudo(){ if [ "$(id -u)" = 0 ]; then "$@"; elif command -v sudo >/dev/null 2>&1; then sudo "$@"; else echo "pkg: need root/sudo for: $*" >&2; return 1; fi; }

# install REAL package names directly via the detected manager (no logical mapping) —
# for sets like the virt stack that are already manager-specific (pds_virt_pkgs).
pkg_install_raw(){
  [ $# -gt 0 ] || return 0
  [ -n "${PDS_PKGMGR+x}" ] || pds_detect_pkgmgr
  [ -n "${PDS_PKGMGR:-}" ] || { echo "pkg: no supported package manager for: $*" >&2; return 1; }
  case "$PDS_PKGMGR" in
    apt-get) _pkg_sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq || true
             _pkg_sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@";;
    dnf)     _pkg_sudo dnf install -y "$@";;
    yum)     _pkg_sudo yum install -y "$@";;
    pacman)  _pkg_sudo pacman -Sy --needed --noconfirm "$@";;
    zypper)  _pkg_sudo zypper --non-interactive install "$@";;
    apk)     _pkg_sudo apk add "$@";;
    brew)    brew install "$@";;
  esac
}

# install the MISSING logical prereqs via PDS_PKGMGR (idempotent). nonzero + guidance if it can't.
pkg_install(){
  [ -n "${PDS_OS_ID:-}" ] || pds_detect_os; [ -n "${PDS_PKGMGR+x}" ] || pds_detect_pkgmgr
  local miss; miss="$(pds_pkg_missing "$@")"
  [ -n "$miss" ] || return 0
  if [ -z "${PDS_PKGMGR:-}" ]; then echo "pkg: no supported package manager — please install: $miss" >&2; return 1; fi
  local names; names="$(_pkg_names $miss)"; [ -n "$names" ] || return 0
  case "$PDS_PKGMGR" in
    apt-get) _pkg_sudo env DEBIAN_FRONTEND=noninteractive apt-get update -qq || true
             _pkg_sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends $names;;
    dnf)     _pkg_sudo dnf install -y $names;;
    yum)     _pkg_sudo yum install -y $names;;
    pacman)  _pkg_sudo pacman -Sy --needed --noconfirm $names;;
    zypper)  _pkg_sudo zypper --non-interactive install $names;;
    apk)     _pkg_sudo apk add $names;;
    brew)    brew install $names;;
  esac
}
