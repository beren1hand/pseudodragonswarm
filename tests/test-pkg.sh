#!/usr/bin/env bash
# tests/test-pkg.sh — unit tests for lib/pkg.sh (host detection + package-name mapping).
# Fast, VM-free, deterministic. Run: bash tests/test-pkg.sh   (exits nonzero on any failure)
set -uo pipefail
HERE="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
. "$HERE/../lib/pkg.sh"
n=0; pass=0
eq(){ n=$((n+1)); if [ "$2" = "$3" ]; then pass=$((pass+1)); printf 'ok %d - %s\n' "$n" "$1"; else printf 'not ok %d - %s (got [%s] want [%s])\n' "$n" "$1" "$2" "$3"; fi; }
tt(){ n=$((n+1)); if eval "$2" >/dev/null 2>&1; then pass=$((pass+1)); printf 'ok %d - %s\n' "$n" "$1"; else printf 'not ok %d - %s\n' "$n" "$1"; fi; }

# --- package-name mapping per manager (names genuinely differ across distros) ---
PDS_PKGMGR=apt-get; eq "apt: gnupg stays gnupg"          "$(_pkg_name gnupg)" "gnupg"
PDS_PKGMGR=dnf;     eq "dnf: gnupg -> gnupg2"            "$(_pkg_name gnupg)" "gnupg2"
PDS_PKGMGR=pacman;  eq "pacman: python3 -> python"       "$(_pkg_name python3)" "python"
PDS_PKGMGR=pacman;  eq "pacman: openssh-server -> openssh" "$(_pkg_name openssh-server)" "openssh"
PDS_PKGMGR=zypper;  eq "zypper: pass -> password-store"  "$(_pkg_name pass)" "password-store"
PDS_PKGMGR=zypper;  eq "zypper: gnupg -> gpg2"           "$(_pkg_name gnupg)" "gpg2"
PDS_PKGMGR=apk;     eq "apk: openssh-server -> openssh"  "$(_pkg_name openssh-server)" "openssh"
PDS_PKGMGR=brew;    eq "brew: openssh-server skipped"    "$(_pkg_name openssh-server)" ""
PDS_PKGMGR=brew;    eq "brew: npm skipped (bundled)"     "$(_pkg_name npm)" ""
PDS_PKGMGR=brew;    eq "brew: nodejs -> node"            "$(_pkg_name nodejs)" "node"

# --- binary probe (logical -> binary to test presence) ---
eq "probe: nodejs -> node"          "$(_pkg_bin nodejs)" "node"
eq "probe: gnupg -> gpg"            "$(_pkg_bin gnupg)" "gpg"
eq "probe: openssh-server -> sshd"  "$(_pkg_bin openssh-server)" "sshd"

# --- missing detection (bash is present everywhere; a fake pkg is missing) ---
eq "missing: bash present"          "$(pds_pkg_missing bash)" ""
eq "missing: fake pkg absent"       "$(pds_pkg_missing pds_nope_xyz)" "pds_nope_xyz"

# --- preview command shape per manager ---
PDS_PKGMGR=dnf;    case "$(pkg_cmd_preview pds_nope_xyz)" in *"dnf install -y pds_nope_xyz"*) eq "preview: dnf shape" 1 1;; *) eq "preview: dnf shape" 0 1;; esac
PDS_PKGMGR=pacman; case "$(pkg_cmd_preview pds_nope_xyz)" in *"pacman -S --needed"*) eq "preview: pacman shape" 1 1;; *) eq "preview: pacman shape" 0 1;; esac
PDS_PKGMGR="";     eq "preview: no mgr -> guidance" "$(pkg_cmd_preview pds_nope_xyz | grep -c 'no supported')" "1"

# --- macOS family detection from kernel ---
tt "detect: a real os-release yields an ID on Linux, or macos on Darwin" 'pds_detect_os; [ -n "$PDS_OS_ID" ]'

# --- detection on THIS host actually finds a manager ---
# --- virt-stack packages per manager ---
PDS_PKGMGR=apt-get; case "$(pds_virt_pkgs)" in *qemu-kvm*libvirt-daemon-system*virtinst*) eq "virt: apt set"    1 1;; *) eq "virt: apt set"    0 1;; esac
PDS_PKGMGR=dnf;     case "$(pds_virt_pkgs)" in *qemu-kvm*libvirt*virt-install*)           eq "virt: dnf set"    1 1;; *) eq "virt: dnf set"    0 1;; esac
PDS_PKGMGR=pacman;  case "$(pds_virt_pkgs)" in *qemu-full*libvirt*)                       eq "virt: pacman set" 1 1;; *) eq "virt: pacman set" 0 1;; esac
PDS_PKGMGR=brew;    eq "virt: brew empty (not a libvirt host)" "$(pds_virt_pkgs)" ""

pds_detect_pkgmgr
tt "detect: found a package manager on this host" '[ -n "$PDS_PKGMGR" ]'

printf '# %d/%d unit tests passed\n' "$pass" "$n"
[ "$pass" = "$n" ]
