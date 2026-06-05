"""Loads the REAL orchestrator (libexec/pds-forge) so the unit tests exercise SHIPPING
code, not a drifting copy. The real file's top level is import-safe (imports, constants,
regexes, and defs behind an __main__ guard), so loading it connects to no IRC server and
spawns no bot. Re-exports parse_over, forge_round, OVER_RE, BUDGET_RE, TRIGGER_RE, CYCLOPES,
MEMBERS, Forge, Conn for the tests."""
import os
from importlib.machinery import SourceFileLoader

_real = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "libexec", "pds-forge"))
_m = SourceFileLoader("pds_forge_real", _real).load_module()
globals().update({k: v for k, v in vars(_m).items() if not k.startswith("__")})
