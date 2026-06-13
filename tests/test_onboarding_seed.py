#!/usr/bin/env python3
"""Unit tests for libexec/pds-seed-claude-onboarding — the flags that let a fresh
`claude --remote-control` bot start without stalling on the welcome/theme/trust prompts.

Pins the bug that cost a debugging cycle: workspace trust is keyed to the folder Claude
runs in (its cwd == the brain), so the trust flags MUST land under projects[<brain>],
not some other path. Also checks we merge (keep a user's theme) rather than clobber.
"""
import json
import os
import tempfile
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
_real = os.path.normpath(os.path.join(HERE, "..", "libexec", "pds-seed-claude-onboarding"))
seedmod = SourceFileLoader("pds_seed_onboarding", _real).load_module()


class TestOnboardingSeed(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.cfg = os.path.join(self.dir, ".claude.json")
        self.brain = "/var/lib/pseudodragonswarm/brains/vault"

    def _seed(self, **pre):
        if pre:
            json.dump(pre, open(self.cfg, "w"))
        return seedmod.seed(self.cfg, [self.brain])

    def test_creates_file_when_absent(self):
        self.assertFalse(os.path.exists(self.cfg))
        self._seed()
        self.assertTrue(os.path.exists(self.cfg))

    def test_top_level_onboarding_completed(self):
        d = self._seed()
        self.assertTrue(d["hasCompletedOnboarding"])
        self.assertIn("theme", d)

    def test_trust_flags_keyed_to_the_brain_path(self):
        d = self._seed()
        self.assertIn(self.brain, d["projects"])
        e = d["projects"][self.brain]
        for k in ("hasTrustDialogAccepted", "hasCompletedProjectOnboarding",
                  "hasClaudeMdExternalIncludesApproved", "hasClaudeMdExternalIncludesWarningShown"):
            self.assertTrue(e[k], k)

    def test_trust_not_set_for_some_other_path(self):
        # the exact bug: trust under the wrong key (e.g. the ssh user's home) does nothing
        d = self._seed()
        self.assertNotIn("/home/dev", d["projects"])

    def test_keeps_user_chosen_theme(self):
        d = self._seed(theme="light")
        self.assertEqual(d["theme"], "light")          # don't clobber a real preference

    def test_preserves_unrelated_keys(self):
        d = self._seed(oauthAccount={"emailAddress": "x@y.z"}, numStartups=15)
        self.assertEqual(d["numStartups"], 15)
        self.assertEqual(d["oauthAccount"]["emailAddress"], "x@y.z")

    def test_idempotent(self):
        d1 = self._seed()
        d2 = seedmod.seed(self.cfg, [self.brain])
        self.assertEqual(d1, d2)

    def test_multiple_brains(self):
        d = seedmod.seed(self.cfg, ["/srv/a", "/srv/b"])
        self.assertTrue(d["projects"]["/srv/a"]["hasTrustDialogAccepted"])
        self.assertTrue(d["projects"]["/srv/b"]["hasTrustDialogAccepted"])

    def test_corrupt_json_is_recovered(self):
        open(self.cfg, "w").write("{not valid json")
        d = seedmod.seed(self.cfg, [self.brain])         # must not raise
        self.assertTrue(d["hasCompletedOnboarding"])
        self.assertEqual(json.load(open(self.cfg))["hasCompletedOnboarding"], True)


if __name__ == "__main__":
    unittest.main()
