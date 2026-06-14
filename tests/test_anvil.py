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


class Artificers(unittest.TestCase):
    def test_only_sysadmins(self):
        got = anvil.artificers(ROLES)
        self.assertCountEqual(got, ["hephaestus", "brontes"])
        self.assertNotIn("jane", got)   # assistant
        self.assertNotIn("tron", got)   # security

    def test_marker_path_under_state_anvil(self):
        self.assertTrue(anvil.marker("brontes").endswith("/state/anvil/brontes.restrict"))


class Leash(unittest.TestCase):
    """The dontAsk settings leash: read + talk + edit ONLY the shared todo board."""

    def test_writes_scoped_to_todo_only(self):
        perms = anvil._leash_blob()["permissions"]
        td = anvil.TODO_DIR.lstrip("/")
        self.assertIn("Read", perms["allow"])
        self.assertIn("Edit(//%s/**)" % td, perms["allow"])
        self.assertIn("Write(//%s/**)" % td, perms["allow"])
        # no allow rule may grant Bash or a write/edit outside comms/todo
        for a in perms["allow"]:
            self.assertNotIn("Bash", a)
            if a.startswith(("Edit(", "Write(")):
                self.assertIn("/comms/todo/", a)

    def test_shell_and_network_denied(self):
        deny = anvil._leash_blob()["permissions"]["deny"]
        for tool in ("Bash", "WebFetch", "WebSearch"):
            self.assertIn(tool, deny)

    def test_todo_dir_is_under_comms(self):
        self.assertTrue(anvil.TODO_DIR.endswith("/comms/todo"))
        # leash file lives in the root-owned, non-group-writable state/anvil
        self.assertTrue(anvil.RESTRICTED_SETTINGS.endswith("/state/anvil/restricted.settings.json"))


if __name__ == "__main__":
    unittest.main()
