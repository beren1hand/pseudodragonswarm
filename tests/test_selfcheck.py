#!/usr/bin/env python3
"""Hermetic unit tests for pds-selfcheck's check functions. Each check takes explicit paths / an
is-active callable, so we exercise them against tempdir fixtures + fakes — no live system touched.

Run: python3 tests/test_selfcheck.py
"""
import json
import os
import shutil
import sys
import tempfile
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
sc = SourceFileLoader("pds_selfcheck", os.path.join(LIBEXEC, "pds-selfcheck")).load_module()

_fails, _tmp = [], []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def mkswarm(bots_rows, settings=None):
    """A throwaway SWARM_ROOT with state/bots.tsv and each bot's .claude/settings.json."""
    root = tempfile.mkdtemp(); _tmp.append(root)
    os.makedirs(os.path.join(root, "state"))
    with open(os.path.join(root, "state", "bots.tsv"), "w") as f:
        for r in bots_rows:
            f.write("\t".join(r) + "\n")
    for bot, sett in (settings or {}).items():
        home = os.path.join(root, "brains", bot)
        os.makedirs(os.path.join(home, ".claude"))
        with open(os.path.join(home, ".claude", "settings.json"), "w") as f:
            json.dump(sett, f)
    return root


def mkprefix(modes):
    """A throwaway PDS_PREFIX with dirs set to the given octal modes."""
    pfx = tempfile.mkdtemp(); _tmp.append(pfx)
    for sub, mode in modes.items():
        d = os.path.join(pfx, sub)
        os.makedirs(d, exist_ok=True)
        os.chmod(d, mode)
    return pfx


# bots.tsv row: name, role, user, tier, home(rel), extra, host
def row(name, role, host="lair"):
    return [name, role, name, "core", "brains/" + name, "universal", host]


# --- check_artificer_bypass -------------------------------------------------------------------
bypass = {"permissions": {"defaultMode": "bypassPermissions"}}
r = mkswarm([row("heph", "sysadmin"), row("jane", "personal")],
            {"heph": bypass, "jane": {"permissions": {}}})
ok, _ = sc.check_artificer_bypass(r)
check("bypass: sysadmin in bypass mode -> PASS (non-sysadmin ignored)", ok is True)

r = mkswarm([row("heph", "sysadmin")], {"heph": {"permissions": {}}})
ok, detail = sc.check_artificer_bypass(r)
check("bypass: sysadmin WITHOUT defaultMode -> FAIL", ok is False and "heph" in detail)

r = mkswarm([row("nephele", "sysadmin", host="cloud")], {})
ok, _ = sc.check_artificer_bypass(r)
check("bypass: non-local (cloud) sysadmin is not checked here", ok is True)


# --- check_opt_traversable --------------------------------------------------------------------
ok, _ = sc.check_opt_traversable(mkprefix({"libexec": 0o2755, "share": 0o2755, "bin": 0o755, "lib": 0o755}))
check("opt: 2755 dirs -> PASS", ok is True)

ok, detail = sc.check_opt_traversable(mkprefix({"libexec": 0o2770, "share": 0o2755, "bin": 0o755, "lib": 0o755}))
check("opt: libexec 0770 (not o+x) -> FAIL", ok is False and "libexec" in detail)


# --- check_telegram_bridge --------------------------------------------------------------------
r = mkswarm([])
os.makedirs(os.path.join(r, "comms", "transcripts")); open(os.path.join(r, "comms", "transcripts", "telegram.log"), "w").close()
ok, _ = sc.check_telegram_bridge(r, is_active=lambda u: True)
check("telegram: active + no dead-letters -> PASS", ok is True)

faildir = os.path.join(r, "comms", "responses", "failed"); os.makedirs(faildir)
open(os.path.join(faildir, "tg-poppins-123-1.reply"), "w").close()
ok, detail = sc.check_telegram_bridge(r, is_active=lambda u: True)
check("telegram: a dead-lettered send -> FAIL", ok is False and "failed" in detail)

ok, _ = sc.check_telegram_bridge(r, is_active=lambda u: False)
check("telegram: service down -> FAIL", ok is False)


# --- check_core_services ----------------------------------------------------------------------
ok, _ = sc.check_core_services(is_active=lambda u: True, services=["a.service", "b.service"])
check("services: all active -> PASS", ok is True)
ok, detail = sc.check_core_services(is_active=lambda u: u != "b.service", services=["a.service", "b.service"])
check("services: one down -> FAIL (names it)", ok is False and "b.service" in detail)


# --- check_registry_fresh ---------------------------------------------------------------------
# A fixture prefix with a REAL pds-tools (the scanner check_registry_fresh loads) + one manifested
# demo tool, and a matching state/tools.tsv. Then perturb the tsv to prove drift is caught.
DEMO = ("#!/usr/bin/env python3\n#% tool: pds-demo\n#% what: a demo tool\n#% kind: cli\n"
        "#% owner: hephaestus\n#% stage: blessed\nprint('demo')\n")
COLS = "name\tkind\tstage\towner\ttest\tpath\twhat"


def mkregistry(extra_rows="", drop_demo=False):
    pfx = tempfile.mkdtemp(); _tmp.append(pfx)
    sr = tempfile.mkdtemp(); _tmp.append(sr)
    os.makedirs(os.path.join(pfx, "libexec")); os.makedirs(os.path.join(sr, "state"))
    shutil.copy(os.path.join(LIBEXEC, "pds-tools"), os.path.join(pfx, "libexec", "pds-tools"))
    os.chmod(os.path.join(pfx, "libexec", "pds-tools"), 0o755)
    with open(os.path.join(pfx, "libexec", "pds-demo"), "w") as f:
        f.write(DEMO)
    os.chmod(os.path.join(pfx, "libexec", "pds-demo"), 0o755)
    rows = ["# " + COLS,
            "pds-tools\tcli\tblessed\thephaestus\ttests/test_tools_registry.py\tlibexec/pds-tools\tthe registry"]
    if not drop_demo:
        rows.append("pds-demo\tcli\tblessed\thephaestus\t-\tlibexec/pds-demo\ta demo tool")
    if extra_rows:
        rows.append(extra_rows)
    with open(os.path.join(sr, "state", "tools.tsv"), "w") as f:
        f.write("\n".join(rows) + "\n")
    return pfx, sr


pfx, sr = mkregistry()
ok, detail = sc.check_registry_fresh(pfx, sr)
check("registry: tsv matches deployed tree -> PASS", ok is True)

pfx, sr = mkregistry(extra_rows="pds-ghost\tcli\tblessed\thephaestus\t-\tlibexec/pds-ghost\tgone")
ok, detail = sc.check_registry_fresh(pfx, sr)
check("registry: a row with no file on disk -> FAIL (stale)", ok is False and "stale" in detail)

pfx, sr = mkregistry(drop_demo=True)
ok, detail = sc.check_registry_fresh(pfx, sr)
check("registry: a deployed tool absent from the tsv -> FAIL (unsynced)", ok is False and "unsynced" in detail)

ok, detail = sc.check_registry_fresh(tempfile.mkdtemp(), tempfile.mkdtemp())
check("registry: no scanner/registry present -> skipped (PASS)", ok is True and "skipped" in detail)


# --- check_confinement (the fail-closed watcher for the confined-research-worker tier) --------
LANG = [("langdon_symbologist", 1029)]
ok, d = sc.check_confinement(confined=LANG, filtered_uids=lambda: {1029}, session_sandboxed=lambda b: True)
check("confine: jailed uid + sandboxed session -> PASS", ok is True)

ok, d = sc.check_confinement(confined=LANG, filtered_uids=lambda: {1029}, session_sandboxed=lambda b: None)
check("confine: sleeping session (None) is not a breach -> PASS", ok is True)

ok, d = sc.check_confinement(confined=LANG, filtered_uids=lambda: None, session_sandboxed=lambda b: None)
check("confine: egress table ABSENT -> FAIL (fail-open named)", ok is False and "ABSENT" in d)

ok, d = sc.check_confinement(confined=LANG, filtered_uids=lambda: set(), session_sandboxed=lambda b: None)
check("confine: uid not in jail -> FAIL", ok is False and "not egress-jailed" in d)

ok, d = sc.check_confinement(confined=LANG, filtered_uids=lambda: {1029}, session_sandboxed=lambda b: False)
check("confine: hand-run unsandboxed session -> FAIL", ok is False and "NOT sandboxed" in d)

ok, d = sc.check_confinement(confined=[], filtered_uids=lambda: None, session_sandboxed=lambda b: None)
check("confine: no confined bots -> PASS (vacuous)", ok is True)


print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for d in _tmp:
    shutil.rmtree(d, ignore_errors=True)
# Guard the exit: `unittest discover` imports every test_*.py, so a module-level sys.exit would
# abort discovery. Only enforce the code when run as a script (the standalone runner in tests/run).
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
print()
if _fails:
    print("FAILED: %d" % len(_fails)); sys.exit(1)
print("all selfcheck tests passed")
