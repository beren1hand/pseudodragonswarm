#!/usr/bin/env python3
"""Restricted texts are redacted to a metadata card at the corpus layer (pds-corpus::fuse).
Enforced server-side for EVERY consumer, independent of any bot persona."""
import os, sys
from importlib.machinery import SourceFileLoader
PC = SourceFileLoader("pc", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                          "libexec", "pds-corpus")).load_module()

def main():
    restricted = {"distance": 0.1, "document": "SECRET mantra: oṃ ... visualize the deity ...",
                  "metadata": {"title": "A Long-Life Practice", "topics": "Longevity", "restricted": True}}
    openhit = {"distance": 0.2, "document": "Homage to Mañjuśrī, embodiment of wisdom.",
               "metadata": {"title": "Praise to Mañjuśrī", "topics": "Mañjuśrī", "restricted": False}}
    fails = []
    def ck(label, cond):
        print(("  ok  " if cond else " FAIL ") + label);  (fails.append(label) if not cond else None)

    fused = PC.fuse([("leaf", [restricted, openhit])], top_k=6)
    r = next(h for h in fused if h["metadata"]["title"].startswith("A Long-Life"))
    o = next(h for h in fused if h["metadata"]["title"].startswith("Praise"))
    ck("restricted hit is redacted", r.get("redacted") is True)
    ck("restricted practice body is GONE", "SECRET" not in r["document"] and "\u1e63" not in r["document"] and "visualize the deity" not in r["document"])
    ck("restricted card keeps title (ask 'what is it like')", "A Long-Life Practice" in r["document"])
    ck("restricted card keeps topics", "Longevity" in r["document"])
    ck("open hit is UNTOUCHED (full body)", "wisdom" in o["document"] and not o.get("redacted"))
    # truthy variants (chroma may store 1/"true")
    for v in (1, "true", "True", "1", "yes"):
        h = PC.redact_restricted({"document": "x mantra", "metadata": {"restricted": v}})
        ck("redacts restricted=%r" % v, h.get("redacted") is True)
    for v in (False, 0, "", "false", None):
        h = PC.redact_restricted({"document": "open text", "metadata": {"restricted": v}})
        ck("keeps restricted=%r open" % v, not h.get("redacted"))
    print("\n" + ("FAILED: " + "; ".join(fails) if fails else "OK — corpus-layer redaction holds."))
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
