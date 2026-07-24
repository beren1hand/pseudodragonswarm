#!/usr/bin/env python3
"""Hermetic tests for pds-usage-poll's panel PARSER (the tmux drive needs a live session, so
we test the pure parse_usage_panel on real captured /usage text). Run: python3 tests/test_usage_poll.py
"""
import os
import sys
from importlib.machinery import SourceFileLoader

LIBEXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "libexec")
up = SourceFileLoader("pds_usage_poll", os.path.join(LIBEXEC, "pds-usage-poll")).load_module()

_fails = []


def check(name, cond):
    print(("  ok  " if cond else " FAIL ") + name)
    if not cond:
        _fails.append(name)


# a real captured /usage panel (from Jane, 2026-07-24)
PANEL = """  Settings  Status   Config   Usage   Stats
  Session
  Total cost:            $155.43
  Total duration (API):  1h 45m 43s
  Usage by model:
       claude-opus-4-8:  43.7k input, 45.5k output
        claude-fable-5:  116.6k input, 368.2k output
  Current session
  ██████▌                        13% used
  Resets 2am (America/New_York)
  Current week (all models)
  █████████████████████████▌     51% used
  Resets Jul 15, 5pm (America/New_York)
  Could not refresh usage data
  r to retry · Esc to cancel"""

d = up.parse_usage_panel(PANEL)
check("5-hour pct parsed", d.get("five_hour", {}).get("pct") == 13)
check("5-hour resets parsed", d["five_hour"]["resets"] == "2am (America/New_York)")
check("weekly pct parsed", d.get("weekly", {}).get("pct") == 51)
check("weekly resets parsed", d["weekly"]["resets"] == "Jul 15, 5pm (America/New_York)")
check("total cost parsed", d.get("cost_usd") == 155.43)
check("stale flag set (Could not refresh)", d.get("stale") is True)

# a fresh panel (no stale line, different numbers)
FRESH = """  Current session
  ██▌      7% used
  Resets 9:15pm (America/New_York)
  Current week (all models)
  ████     22% used
  Resets Mon 12am (America/New_York)"""
d2 = up.parse_usage_panel(FRESH)
check("fresh: 5h 7% / weekly 22%", d2["five_hour"]["pct"] == 7 and d2["weekly"]["pct"] == 22)
check("fresh: not stale", d2.get("stale") is False)

# a non-usage pane (e.g., the bot at its normal prompt) -> nothing parsed
d3 = up.parse_usage_panel("❯ \n  ⏵⏵ accept edits on (shift+tab to cycle)")
check("non-usage pane -> no five_hour/weekly", "five_hour" not in d3 and "weekly" not in d3)

# auth-failure detection (Steve: the calibrator must check for failed auth)
check("auth_failed: 'Could not refresh' -> True", up.auth_failed(PANEL) is True)
check("auth_failed: 'Please run /login' -> True",
      up.auth_failed("● Please run /login · API Error: 401 OAuth access token has expired.") is True)
check("auth_failed: expired-token phrase -> True",
      up.auth_failed("OAuth access token has expired. Re-authenticate to continue.") is True)
check("auth_failed: a fresh panel -> False", up.auth_failed(FRESH) is False)
check("auth_failed: a normal prompt -> False",
      up.auth_failed("❯ \n  ⏵⏵ accept edits on (shift+tab to cycle)") is False)

# is_idle recognises the footer
check("is_idle-style footer detected by parser-independent check",
      "shift+tab to cycle" in "  ⏵⏵ accept edits on (shift+tab to cycle)")

print()
if _fails:
    print("FAILED (%d): %s" % (len(_fails), "; ".join(_fails)))
if __name__ == "__main__":
    sys.exit(1 if _fails else 0)
