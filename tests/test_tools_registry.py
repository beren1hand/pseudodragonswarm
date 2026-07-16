#!/usr/bin/env python3
"""Unit tests for pds-tools (the tool registry, SPEC §6.4) — hermetic: a temp
prefix tree + temp SWARM_ROOT, no live system touched. Covers manifest parsing
(in-file + sidecar), tree scanning (manifested / unmanifested / plugins),
registry round-trip, search, the `new` dedup refusal, and the `graduate`
no-test refusal (the ratchet's teeth)."""
import os
import shutil
import tempfile
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
mod = SourceFileLoader("pds_tools", os.path.join(REPO, "libexec", "pds-tools")).load_module()

MANIFESTED = """#!/usr/bin/env python3
#% tool: pds-frob
#% what: frobnicates the swarm
#% kind: cli
#% owner: hephaestus
#% test: tests/test_frob.py
#% stage: blessed
print("frob")
"""

PROTOTYPE = """#!/usr/bin/env python3
#% tool: lair-gizmo
#% what: a gizmo still on the forge floor
#% kind: cli
#% owner: hephaestus
#% stage: prototype
print("gizmo")
"""


class ToolsRegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.prefix = os.path.join(self.tmp, "opt")
        for d in ("libexec", "bin", "lib", "share", "plugins/house/libexec"):
            os.makedirs(os.path.join(self.prefix, d))
        self.swarm = os.path.join(self.tmp, "swarm")
        os.makedirs(os.path.join(self.swarm, "state"))
        mod.SWARM_ROOT = self.swarm
        mod.PREFIX = self.prefix

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def _tool(self, rel, body, mode=0o755):
        p = os.path.join(self.prefix, rel)
        with open(p, "w") as f:
            f.write(body)
        os.chmod(p, mode)
        return p

    # ---------------- manifest parsing ----------------

    def test_parse_manifest_block(self):
        p = self._tool("libexec/pds-frob", MANIFESTED)
        m = mod.parse_manifest(p)
        self.assertEqual(m["tool"], "pds-frob")
        self.assertEqual(m["kind"], "cli")
        self.assertEqual(m["test"], "tests/test_frob.py")

    def test_parse_manifest_none_when_absent(self):
        p = self._tool("libexec/pds-bare", "#!/bin/bash\n# a bare tool\necho hi\n")
        self.assertIsNone(mod.parse_manifest(p))

    def test_parse_manifest_block_is_contiguous(self):
        # a stray #% line AFTER the block ends must not join it
        body = "#!/bin/bash\n#% tool: pds-x\n#% what: w\n#% kind: cli\n#% owner: h\n#% stage: blessed\necho\n#% test: sneaky.py\n"
        p = self._tool("libexec/pds-x", body)
        m = mod.parse_manifest(p)
        self.assertNotIn("test", m)

    def test_parse_sidecar_toml(self):
        p = self._tool("libexec/pds-bin", "\x7fELF fake binary")
        with open(p + ".tool.toml", "w") as f:
            f.write('tool = "pds-bin"\nwhat = "a compiled thing"\nkind = "cli"\n'
                    'owner = "hephaestus"\nstage = "blessed"\n')
        m = mod.parse_manifest(p)
        self.assertEqual(m["what"], "a compiled thing")

    def test_validate_catches_bad_vocab_and_name_mismatch(self):
        p = self._tool("libexec/pds-wrongname", MANIFESTED)  # manifest says pds-frob
        problems = []
        self.assertFalse(mod.validate(mod.parse_manifest(p), p, problems))
        self.assertTrue(any("!= filename" in x for x in problems))
        problems = []
        bad = dict(tool="pds-y", what="w", kind="blender", stage="larval")
        self.assertFalse(mod.validate(bad, "/x/pds-y", problems))
        self.assertEqual(len(problems), 2)  # bad kind + bad stage

    # ---------------- scanning ----------------

    def test_scan_finds_manifested_unmanifested_and_plugins(self):
        self._tool("libexec/pds-frob", MANIFESTED)
        self._tool("libexec/pds-bare", "#!/bin/bash\n# a bare legacy tool\necho\n")
        self._tool("plugins/house/libexec/pds-broom", MANIFESTED.replace("pds-frob", "pds-broom"))
        rows, unman, problems = mod.scan_tree(self.prefix)
        byname = {r["name"]: r for r in rows}
        self.assertIn("pds-frob", byname)
        self.assertIn("pds-broom", byname)                      # plugin scanned
        self.assertEqual(byname["pds-broom"]["path"], "plugins/house/libexec/pds-broom")
        # unmanifested: visible debt, not silence — blessed row with owner '-'
        self.assertEqual(unman, ["pds-bare"])
        self.assertEqual(byname["pds-bare"]["owner"], "-")
        self.assertEqual(byname["pds-bare"]["stage"], "blessed")
        self.assertEqual(byname["pds-bare"]["what"], "a bare legacy tool")

    def test_scan_skips_nonexecutable_outside_lib(self):
        self._tool("libexec/notes.txt", "not a tool", mode=0o644)
        self._tool("lib/helper.sh", "# a sourced lib\ntrue\n", mode=0o644)  # lib/ still counts
        rows, _, _ = mod.scan_tree(self.prefix)
        names = {r["name"] for r in rows}
        self.assertNotIn("notes.txt", names)
        self.assertIn("helper.sh", names)

    # ---------------- registry io + search ----------------

    def test_registry_roundtrip_and_declared_preserved_by_sync_merge(self):
        self._tool("libexec/pds-frob", MANIFESTED)
        rows, _, _ = mod.scan_tree(self.prefix)
        proto = {"name": "lair-gizmo", "kind": "cli", "stage": "prototype",
                 "owner": "hephaestus", "test": "-",
                 "path": "/abs/work/lair-gizmo", "what": "a gizmo"}
        mod.write_registry(rows + [proto])
        back = mod.read_registry()
        self.assertEqual({r["name"] for r in back}, {"pds-frob", "lair-gizmo"})
        # the sync merge rule: declared rows (absolute path) survive a rescan
        declared = [r for r in back if os.path.isabs(r["path"])]
        self.assertEqual(declared[0]["name"], "lair-gizmo")

    def test_search_matches_name_and_what_all_terms(self):
        mod.write_registry([
            {"name": "pds-frob", "kind": "cli", "stage": "blessed", "owner": "h",
             "test": "-", "path": "libexec/pds-frob", "what": "frobnicates the swarm"},
            {"name": "pds-other", "kind": "cli", "stage": "blessed", "owner": "h",
             "test": "-", "path": "libexec/pds-other", "what": "does something else"},
        ])
        rows = mod.read_registry()
        self.assertEqual(len(mod.search_rows(rows, ["frob"])), 1)
        self.assertEqual(len(mod.search_rows(rows, ["swarm", "frob"])), 1)  # all terms
        self.assertEqual(len(mod.search_rows(rows, ["swarm", "else"])), 0)  # across rows: no
        self.assertEqual(len(mod.search_rows(rows, ["PDS-OTHER"])), 1)      # case-insensitive

    def test_is_real_test_semantics(self):
        self.assertTrue(mod.is_real_test("tests/test_x.py"))
        self.assertFalse(mod.is_real_test("-"))
        self.assertFalse(mod.is_real_test("none:needs a VM"))  # honest opt-out ≠ tested

    # ---------------- the refusals (the teeth) ----------------

    def test_new_refuses_exact_and_fuzzy_duplicates(self):
        mod.write_registry([
            {"name": "pds-telegram", "kind": "daemon", "stage": "blessed", "owner": "h",
             "test": "-", "path": "libexec/pds-telegram", "what": "Telegram bridge"},
        ])
        cwd = os.getcwd()
        os.chdir(self.tmp)
        try:
            self.assertEqual(mod.cmd_new(["pds-telegram", "--what", "telegram thing"]), 1)
            self.assertEqual(mod.cmd_new(["tg-bridge2", "--what", "another telegram bridge"]), 1)
            self.assertFalse(os.path.exists("tg-bridge2"))
            # unrelated name+what scaffolds fine
            self.assertEqual(mod.cmd_new(["pds-zork", "--what", "underground empire mapper"]), 0)
            self.assertTrue(os.path.exists("pds-zork"))
            self.assertIn("#% stage: prototype", open("pds-zork").read())
        finally:
            os.chdir(cwd)

    def test_graduate_refuses_untested_prototype(self):
        proto_path = os.path.join(self.tmp, "lair-gizmo")
        with open(proto_path, "w") as f:
            f.write(PROTOTYPE)
        os.chmod(proto_path, 0o755)
        mod.write_registry([{"name": "lair-gizmo", "kind": "cli", "stage": "prototype",
                             "owner": "hephaestus", "test": "-",
                             "path": proto_path, "what": "a gizmo"}])
        self.assertEqual(mod.cmd_graduate(["lair-gizmo"]), 1)  # no test: -> REFUSED
        self.assertTrue(os.path.exists(proto_path))            # nothing moved

    def test_declare_validates_before_touching_registry(self):
        # unmanifested file -> refused with guidance, registry untouched
        p = os.path.join(self.tmp, "bare-tool")
        with open(p, "w") as f:
            f.write("#!/bin/bash\necho\n")
        os.chmod(p, 0o755)
        self.assertEqual(mod.cmd_declare([p]), 1)
        self.assertEqual(mod.read_registry(), [])
        # blessed-stage manifest -> refused (declare is prototypes-only)
        b = os.path.join(self.tmp, "pds-frob")
        with open(b, "w") as f:
            f.write(MANIFESTED)
        os.chmod(b, 0o755)
        self.assertEqual(mod.cmd_declare([b]), 1)

    # ---------------- catalog ----------------

    def test_catalog_written_with_counts(self):
        self._tool("libexec/pds-frob", MANIFESTED)
        self._tool("libexec/pds-bare", "#!/bin/bash\n# bare\necho\n")
        rows, _, _ = mod.scan_tree(self.prefix)
        mod.write_catalog(rows, self.prefix)
        cat = open(os.path.join(self.prefix, "share", "TOOLS.md")).read()
        self.assertIn("2 blessed", cat)
        self.assertIn("1 unmanifested", cat)
        self.assertIn("**pds-frob**", cat)


if __name__ == "__main__":
    unittest.main()
