#!/usr/bin/env python3
"""Hermetic tests for pds-auth-broker's config resolution and realm scoping — the two things
the 2026-07-28 "dashboard auth is dead" fix turned on. No live state, no secrets, no network:
every path is redirected at a tempdir and the ingest values are fakes.

Regressions under test:
  1. The broker runs as ROOT, so its old `~/.config/pds-dash/ingest.env` default resolved to
     /root and found nothing — the dashboard's "start login" clicks fell into the void. The fix
     resolves $PDS_DASH_INGEST_ENV -> /etc/pseudodragonswarm/dash-ingest.env -> legacy home.
  2. The registry is swarm-wide (git-synced across realms), so a Lair broker must NOT try to
     drive a cloud-resident bot (its brain isn't here). serves() gates on the realm column.

Run: python3 tests/test_auth_broker.py
"""
import os
import shutil
import sys
import tempfile
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
ab = SourceFileLoader("pds_auth_broker", os.path.join(LIBEXEC, "pds-auth-broker")).load_module()

_fails, _tmp = [], []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


def tmpfile(text):
    fd, p = tempfile.mkstemp()
    _tmp.append(p)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    return p


def reg_line(name, user, home, realm):
    # registry shape: name \t role \t user \t tier \t home \t reach \t realm
    return "\t".join([name, "role", user, "core", home, "universal", realm])


# ---- config path resolution (the root-run-broker bug) --------------------------------------
os.environ.pop("PDS_DASH_INGEST_ENV", None)
existing_canon = tmpfile("DASH_INGEST_URL=https://canon.test/ingest\nDASH_INGEST_TOKEN=canontok\n")
ab.CANON_INGEST = existing_canon
ab.LEGACY_INGEST = "/nonexistent/home/.config/pds-dash/ingest.env"

check("path: canonical /etc file wins when present (root can read it)",
      ab.ingest_env_path() == existing_canon)

env_override = tmpfile("DASH_INGEST_URL=https://override.test/ingest\nDASH_INGEST_TOKEN=envtok\n")
os.environ["PDS_DASH_INGEST_ENV"] = env_override
check("path: $PDS_DASH_INGEST_ENV overrides everything",
      ab.ingest_env_path() == env_override)
os.environ.pop("PDS_DASH_INGEST_ENV", None)

ab.CANON_INGEST = "/nonexistent/etc/pseudodragonswarm/dash-ingest.env"
check("path: falls back to legacy home path when neither env nor /etc present",
      ab.ingest_env_path() == ab.LEGACY_INGEST)

# ---- dash_cfg parses URL+token and strips /ingest -> base ----------------------------------
cfg = tmpfile("DASH_INGEST_URL=https://dash.example.test/ingest\nDASH_INGEST_TOKEN=faketok123\n")
os.environ["PDS_DASH_INGEST_ENV"] = cfg
base, tok = ab.dash_cfg()
check("dash_cfg: base URL is the ingest URL minus /ingest", base == "https://dash.example.test")
check("dash_cfg: token parsed verbatim", tok == "faketok123")
os.environ.pop("PDS_DASH_INGEST_ENV", None)

missing = os.path.join(tempfile.mkdtemp(), "gone.env"); _tmp.append(os.path.dirname(missing))
os.environ["PDS_DASH_INGEST_ENV"] = missing
check("dash_cfg: absent config -> empty base (broker no-ops, never crashes)", ab.dash_cfg() == ("", ""))
os.environ.pop("PDS_DASH_INGEST_ENV", None)

# ---- local_realm from pds.conf -------------------------------------------------------------
ab.CONF = tmpfile("SWARM_ROOT=/x\nSWARM_HOST=cloud\nHUMAN=steve\n")
check("local_realm: reads SWARM_HOST", ab.local_realm() == "cloud")
ab.CONF = tmpfile("SWARM_ROOT=/x\nHUMAN=steve\n")   # no SWARM_HOST line
check("local_realm: missing SWARM_HOST -> founding realm", ab.local_realm() == ab.FOUNDING_REALM)
ab.CONF = "/nonexistent/pds.conf"
check("local_realm: no conf at all -> founding realm", ab.local_realm() == ab.FOUNDING_REALM)

# ---- bot_realm + serves (the multi-realm safety) -------------------------------------------
ab.REG = tmpfile("\n".join([
    reg_line("brontes", "brontes", "brains/sysadmins/brontes_artificer", "lair"),
    reg_line("autoneblo", "autoneblo", "brains/gpps/autoneblo_polisci", "cloud"),
    reg_line("legacy", "legacy", "brains/old/legacy_bot", ""),   # pre-realm-column row
]) + "\n")

check("bot_realm: lair bot", ab.bot_realm("brontes") == "lair")
check("bot_realm: cloud bot", ab.bot_realm("autoneblo") == "cloud")
check("bot_realm: blank realm column -> founding realm", ab.bot_realm("legacy") == ab.FOUNDING_REALM)
check("bot_realm: bot absent from registry -> None", ab.bot_realm("ghost") is None)

# a Lair broker (mine='lair')
check("serves: Lair broker drives a lair bot", ab.serves("brontes", "lair") is True)
check("serves: Lair broker SKIPS a cloud bot (its brain isn't here)",
      ab.serves("autoneblo", "lair") is False)
check("serves: Lair broker drives a blank-realm legacy bot", ab.serves("legacy", "lair") is True)
check("serves: unknown bot passes through (gets a clear 'unknown bot' failure, not silence)",
      ab.serves("ghost", "lair") is True)

# a cloud broker (mine='cloud') — the SAME shared registry, opposite verdicts
check("serves: cloud broker drives its cloud bot", ab.serves("autoneblo", "cloud") is True)
check("serves: cloud broker SKIPS a lair bot", ab.serves("brontes", "cloud") is False)
check("serves: cloud broker SKIPS a blank/legacy (founding=lair) bot", ab.serves("legacy", "cloud") is False)

# ---- bot_row: a registry home that drifted off the filesystem falls back to the passwd home ----
# (the 2026-07-28 nephele bug: registry col-5 said brains/sysadmins/nephele_artificer, but the brain
# lives at the passwd home brains/nephele — claude opened in a nonexistent dir and login died.)
import types
realdir = tempfile.mkdtemp(); _tmp.append(realdir)                  # a registry home that EXISTS
ab.REG = tmpfile("\n".join([
    reg_line("here", "here", realdir, "lair"),
    reg_line("drifted", "drifted", "brains/sysadmins/ghost_artificer", "cloud"),   # col-5 missing
]) + "\n")
_realpwd = ab.pwd
ab.pwd = types.SimpleNamespace(getpwnam=lambda u: types.SimpleNamespace(pw_dir="/passwd/home/" + u))
try:
    _, h_here = ab.bot_row("here")
    _, h_drift = ab.bot_row("drifted")
finally:
    ab.pwd = _realpwd
check("bot_row: an existing registry home is used as-is", h_here == realdir)
check("bot_row: a drifted registry home falls back to the passwd home", h_drift == "/passwd/home/drifted")

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
for t in _tmp:
    if os.path.isdir(t):
        shutil.rmtree(t, ignore_errors=True)
    elif os.path.exists(t):
        os.remove(t)
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
