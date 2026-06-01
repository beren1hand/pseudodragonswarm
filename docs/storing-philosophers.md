# Storing & distributing autophilosophers

A philosopher bot is three things:

| part | size | nature |
|------|------|--------|
| **persona** (`soul.md`, `directions.md`, `philosopher.toml`) | KB | text, human-edited |
| **corpus** (`corpus/en/*.txt`, `corpus/orig/*.txt`) | KB–few MB | public-domain source texts |
| **index** (Chroma: embedded chunks) | tens–hundreds of MB | derived binary (bge-m3 vectors) |

The persona + corpus are small, human-readable, and want review/contribution.
The **index is the expensive artifact** — embedding thousands of chunks with bge-m3
takes minutes-to-hours on CPU. That split drives the design.

## Options considered
1. **Everything in the main repo** — ✗ index bloat (380 MB for just the first three);
   git is bad at large binaries.
2. **Per-philosopher GitHub repos** — good for persona+corpus (PR-able, versioned),
   but the index needs git-LFS quotas or release assets — awkward for 100s of MB.
3. **Per-philosopher HuggingFace repos** — HF *is* built for large data artifacts:
   free, CDN-backed, versioned, `hf download` to pull. The prebuilt index is exactly
   "the embedded weights already" — install skips embedding entirely. This is the
   right home for the heavy bit.

## Recommendation — hybrid (git persona/corpus + HF prebuilt index)

Standardize a **portable philosopher bundle** that maps cleanly to either host:

```
philosophers/<name>/
  philosopher.toml     # name, role, collection, embedder=bge-m3, sources[], hf_repo (optional)
  soul.md  directions.md
  corpus/en/*.txt  corpus/orig/*.txt        # public-domain
  index/               # prebuilt Chroma (optional — fetched from HF or built from corpus)
```

- **Persona + corpus** live in git (the OSS repo's `plugins/autophilosophers/philosophers/<name>/`,
  or a community per-philosopher git repo). Small, reviewable, fully reproducible.
- **Prebuilt index** lives in a **HuggingFace dataset repo** per philosopher
  (`pseudodragon/<name>`). Large, free, fast.
- **Install resolves the index in this order:**
  1. `--index-src <dir>` (local prebuilt) — what we use in the dev VM today;
  2. HF prebuilt (`hf download pseudodragon/<name>`) — fast path, no embedding;
  3. **re-ingest from `corpus/`** with `ingest` (bge-m3) — reproducible fallback, needs Ollama.

So: **fast installs** (prebuilt index), **full reproducibility** (corpus + ingest),
**contributability** (git persona/corpus), **no main-repo bloat**.

### The one caveat — pin the embedder
A prebuilt index is only reusable if queries are embedded with the **same model**
(bge-m3, 1024-dim). `philosopher.toml` pins `embedder = "bge-m3"`; the retrieve hook
uses it. A different embedder ⇒ re-ingest from `corpus/`.

## Why HF over per-philosopher GitHub (the "why would one do this")
The index is the costly output. Shipping it prebuilt means a user adds a philosopher
in seconds instead of waiting on CPU embedding. HF hosts large files free + CDN-fast +
versioned, and is the de-facto home for this kind of artifact. GitHub stays the home of
the *source of truth* (persona + public-domain corpus); HF is the *cache of the build*.
