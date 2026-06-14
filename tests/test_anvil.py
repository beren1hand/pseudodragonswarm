"""Unit tests for pds-anvil's guards — the 'only artificers talk to artificers'
seating rule and roster derivation. The interactive loop + root dispatch are
proven live; here we cover the pure logic. stdlib unittest only.
"""
import os
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODPATH = HERE.parent / "libexec" / "pds-anvil"
anvil = SourceFileLoader("pds_anvil", str(MODPATH)).load_module()

ROLES = {"hephaestus": "sysadmin", "brontes": "sysadmin", "jane": "assistant",
         "tron": "security"}


class LoadRoles(unittest.TestCase):
    def test_parses_tsv(self):
        d = Path(tempfile.mkdtemp(prefix="anvil-tsv-"))
        (d / "bots.tsv").write_text("hephaestus\tsysadmin\thephaestus\tcore\n"
                                    "jane\tassistant\tjane\tcore\n")
        roles = anvil.load_roles(str(d / "bots.tsv"))
        self.assertEqual(roles["hephaestus"], "sysadmin")
        self.assertEqual(roles["jane"], "assistant")


class ValidateMembers(unittest.TestCase):
    def test_all_artificers_passes(self):
        self.assertEqual(anvil.validate_members(["hephaestus", "brontes"], ROLES),
                         ["hephaestus", "brontes"])

    def test_any_nonartificer_refused(self):
        # jane (assistant) and tron (security) must NOT be seatable at the anvil
        with self.assertRaises(ValueError):
            anvil.validate_members(["hephaestus", "jane"], ROLES)
        with self.assertRaises(ValueError):
            anvil.validate_members(["tron"], ROLES)

    def test_unknown_bot_refused(self):
        with self.assertRaises(ValueError):
            anvil.validate_members(["ghost"], ROLES)


class DefaultMembers(unittest.TestCase):
    def test_only_live_artificers(self):
        # brontes live, hephaestus not; jane is live but not an artificer
        live = {"brontes"}
        got = anvil.default_members(ROLES, lambda b: b in live)
        self.assertEqual(got, ["brontes"])

    def test_excludes_nonartificers_even_if_live(self):
        got = anvil.default_members(ROLES, lambda b: True)  # all "live"
        self.assertNotIn("jane", got)
        self.assertNotIn("tron", got)
        self.assertCountEqual(got, ["hephaestus", "brontes"])


if __name__ == "__main__":
    unittest.main()
