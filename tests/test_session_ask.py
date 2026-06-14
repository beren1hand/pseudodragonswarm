"""Unit test for pds-session-ask's pure logic (bot->user resolution). The
inject+capture round-trip is proven live against a running bot; here we just
cover the registry lookup. stdlib unittest only.
"""
import os
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODPATH = HERE.parent / "libexec" / "pds-session-ask"

# pds-session-ask imports pds-nexus-voice at load time, which reads config;
# point SWARM_ROOT at a tmpdir first.
_TMP = tempfile.mkdtemp(prefix="sessionask-test-")
os.environ["SWARM_ROOT"] = _TMP
os.environ["PD_VOICE_STATE"] = os.path.join(_TMP, "vstate")

sa = SourceFileLoader("pds_session_ask", str(MODPATH)).load_module()


class LookupUser(unittest.TestCase):
    def test_reads_user_column(self):
        d = Path(tempfile.mkdtemp(prefix="sessionask-tsv-"))
        (d / "bots.tsv").write_text(
            "jane\tassistant\tjane\tcore\n"
            "marvin\tassistant\thephaestus\tcore\n")  # shared-uid case
        old = sa.nv.BOTS_TSV
        try:
            sa.nv.BOTS_TSV = d / "bots.tsv"
            self.assertEqual(sa.lookup_user("jane"), "jane")
            self.assertEqual(sa.lookup_user("marvin"), "hephaestus")
            # unknown bot defaults to its own name
            self.assertEqual(sa.lookup_user("ghost"), "ghost")
        finally:
            sa.nv.BOTS_TSV = old


if __name__ == "__main__":
    unittest.main()
