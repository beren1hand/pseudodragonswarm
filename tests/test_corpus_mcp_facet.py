#!/usr/bin/env python3
"""Unit tests for the corpus MCP client's faceting (pds-corpus-mcp).

A faceted bot (BuddhismBot / sangha) is ONE bot that can narrow the same corpus to a lens
on demand: search_corpus(query, top_k, reading_list). The client-side allowlist
(PDS_CORPUS_READING_LISTS) is the guard that keeps that bot inside its own domain — the
gateway resolves ANY name, so if the client didn't police it, a Buddhism bot could read Kant.

These are pure-logic tests: the module is import-safe without the 'mcp' package (it falls back
to a no-op registrar), and `_ask` (the only socket call) is monkeypatched. The live gateway
counterpart is test_corpus_gateway_live.sh.
"""
import os
import unittest
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.normpath(os.path.join(HERE, "..", "libexec", "pds-corpus-mcp"))


def _load(pin, extra):
    """Load a fresh copy of the module with a given pin + allowlist (both read at import)."""
    os.environ["PDS_CORPUS_READING_LIST"] = pin
    os.environ["PDS_CORPUS_READING_LISTS"] = extra
    # unique name each call so PERMITTED is recomputed from the env we just set
    name = "pcm_%s_%s" % (pin or "none", abs(hash(extra)))
    return SourceFileLoader(name, _SRC).load_module()


class TestResolveReadingList(unittest.TestCase):
    def setUp(self):
        self.m = _load("sangha", "sangha buddha dogen zen theravada tibetan_buddhism sadhanas")

    def test_empty_falls_back_to_pin(self):
        self.assertEqual(self.m.resolve_reading_list(""), ("sangha", None))
        self.assertEqual(self.m.resolve_reading_list("   "), ("sangha", None))
        self.assertEqual(self.m.resolve_reading_list(None), ("sangha", None))

    def test_permitted_lens_passes_through(self):
        for lens in ("dogen", "zen", "theravada", "tibetan_buddhism", "sadhanas", "buddha"):
            self.assertEqual(self.m.resolve_reading_list(lens), (lens, None))

    def test_whitespace_is_trimmed(self):
        self.assertEqual(self.m.resolve_reading_list("  dogen "), ("dogen", None))

    def test_unpermitted_is_refused_with_list(self):
        rl, err = self.m.resolve_reading_list("kant")
        self.assertIsNone(rl)
        self.assertIn("not one of this bot's permitted corpora", err)
        self.assertIn("dogen", err)      # the permitted names are listed back
        self.assertNotIn("kant", err.split("Choose one of:")[1])

    def test_pin_is_always_permitted(self):
        # a single-list bot (no allowlist) still works for its own list, refuses others
        m = _load("kant", "")
        self.assertEqual(m.resolve_reading_list(""), ("kant", None))
        self.assertEqual(m.resolve_reading_list("kant"), ("kant", None))
        self.assertIsNone(m.resolve_reading_list("dogen")[0])


class TestSearchCorpusUsesResolution(unittest.TestCase):
    """search_corpus must search the RESOLVED lens, and must refuse before touching the socket."""

    def setUp(self):
        self.m = _load("sangha", "sangha dogen")
        self.calls = []

        def fake_ask(payload, timeout=130):
            self.calls.append(payload)
            return {"ok": True, "hits": [
                {"corpus": payload["reading_list"], "document": "x", "distance": 0.1, "metadata": {}}
            ], "leaves": [payload["reading_list"]]}
        self.m._ask = fake_ask

    def test_default_searches_pin(self):
        out = self.m.search_corpus("mindfulness")
        self.assertEqual(self.calls[-1]["reading_list"], "sangha")
        self.assertIn("from 'sangha'", out)

    def test_lens_searches_that_lens(self):
        out = self.m.search_corpus("uji", reading_list="dogen")
        self.assertEqual(self.calls[-1]["reading_list"], "dogen")
        self.assertIn("from 'dogen'", out)

    def test_refusal_never_hits_the_socket(self):
        out = self.m.search_corpus("categorical imperative", reading_list="kant")
        self.assertEqual(self.calls, [])                 # _ask was never called
        self.assertIn("permitted corpora", out)


if __name__ == "__main__":
    unittest.main()
