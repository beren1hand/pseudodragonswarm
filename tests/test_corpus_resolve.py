#!/usr/bin/env python3
"""Unit tests for the corpus gateway's reading-list resolution + fusion (pds-corpus).

Resolution is the heart of the "groups are virtual" design: an author resolves to
itself, an ensemble to its members, a node to every author whose parent-chain
(a DAG, multi-parent) reaches it. Fusion merges leaf hits by distance (valid
because every corpus shares the bge-m3 model + metric). No chromadb / Ollama
needed — these exercise pure logic on an in-memory registry.
"""
import os
import sys
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
_real = os.path.normpath(os.path.join(HERE, "..", "libexec", "pds-corpus"))
pc = SourceFileLoader("pds_corpus", _real).load_module()

# a small registry that mirrors the real shape (DAG + multi-parent + ensembles)
REG = {
    "author": {
        "kant": {"collection": "kant_works", "index": "kant", "parents": ["german_idealism"]},
        "hegel": {"collection": "hegel_works", "index": "hegel", "parents": ["german_idealism"]},
        "marcus": {"collection": "marcus_works", "index": "marcus", "parents": ["stoicism"]},
        "nhathanh": {"collection": "thich_nhat_hanh", "index": "nhathanh", "parents": ["vietnamese_zen"]},
        "dogen": {"collection": "dogen", "index": "dogen", "parents": ["soto_zen"]},
        "ambedkar": {"collection": "ambedkar", "index": "ambedkar", "parents": ["navayana", "modern_indian"]},
    },
    "node": {
        "german_idealism": {"parents": ["modern_western"]},
        "stoicism": {"parents": ["ancient_western"]},
        "modern_western": {"parents": ["western"]}, "ancient_western": {"parents": ["western"]},
        "western": {"parents": []},
        "vietnamese_zen": {"parents": ["zen"]}, "soto_zen": {"parents": ["zen"]},
        "zen": {"parents": ["mahayana"]}, "mahayana": {"parents": ["buddhism"]},
        "navayana": {"parents": ["buddhism"]}, "buddhism": {"parents": []},
        "modern_indian": {"parents": ["indian"]}, "indian": {"parents": []},
    },
    "ensemble": {
        "german_idealists": {"members": ["kant", "hegel"]},
        "everything_zen": {"members": ["zen"]},  # ensemble referencing a node
    },
}


class TestResolve(unittest.TestCase):
    def test_author_resolves_to_itself(self):
        self.assertEqual(pc.resolve("kant", REG), ["kant"])

    def test_ensemble_resolves_to_members(self):
        self.assertEqual(pc.resolve("german_idealists", REG), ["hegel", "kant"])

    def test_node_transitive_one_level(self):
        self.assertEqual(pc.resolve("german_idealism", REG), ["hegel", "kant"])

    def test_node_transitive_deep(self):
        # western should pull every western author up the chain
        self.assertEqual(pc.resolve("western", REG), ["hegel", "kant", "marcus"])

    def test_zen_pulls_subschools(self):
        self.assertEqual(pc.resolve("zen", REG), ["dogen", "nhathanh"])

    def test_buddhism_includes_navayana_via_multiparent(self):
        self.assertEqual(pc.resolve("buddhism", REG), ["ambedkar", "dogen", "nhathanh"])

    def test_multiparent_reachable_from_both(self):
        self.assertIn("ambedkar", pc.resolve("indian", REG))
        self.assertIn("ambedkar", pc.resolve("buddhism", REG))

    def test_ensemble_of_a_node(self):
        self.assertEqual(pc.resolve("everything_zen", REG), ["dogen", "nhathanh"])

    def test_unknown_name_is_empty(self):
        self.assertEqual(pc.resolve("nobody", REG), [])

    def test_no_cycle_blowup(self):
        # a self-referential parent must not infinite-loop
        reg = {"author": {"x": {"collection": "x", "parents": ["loop"]}},
               "node": {"loop": {"parents": ["loop"]}}, "ensemble": {}}
        self.assertEqual(pc.resolve("loop", reg), ["x"])


class TestFuse(unittest.TestCase):
    def test_merge_by_distance_global_topk(self):
        per_leaf = [
            ("kant", [{"distance": 0.5, "document": "a", "metadata": {}},
                      {"distance": 0.9, "document": "b", "metadata": {}}]),
            ("hegel", [{"distance": 0.2, "document": "c", "metadata": {}},
                       {"distance": 0.7, "document": "d", "metadata": {}}]),
        ]
        out = pc.fuse(per_leaf, top_k=3)
        self.assertEqual([h["document"] for h in out], ["c", "a", "d"])  # 0.2, 0.5, 0.7
        self.assertEqual(out[0]["corpus"], "hegel")

    def test_topk_caps(self):
        per_leaf = [("a", [{"distance": float(i), "document": str(i), "metadata": {}} for i in range(10)])]
        self.assertEqual(len(pc.fuse(per_leaf, top_k=4)), 4)

    def test_empty(self):
        self.assertEqual(pc.fuse([], top_k=5), [])


if __name__ == "__main__":
    unittest.main()
