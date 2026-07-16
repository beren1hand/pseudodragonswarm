#!/usr/bin/env python3
#% tool: pds-ingest-embed.py
#% what: general write side of the corpus gateway — embed a resource into a corpus as the corpus user
#% kind: cli
#% owner: hephaestus
#% stage: blessed
"""pds-ingest-embed — the GENERAL write side of the corpus gateway.

Runs as the `corpus` user (sole RW principal over the corpora) with the gateway
STOPPED (the caller, pds-ingest-run, owns that dance). Reads a staging directory
of normalized documents — pairs of  <id>.txt  +  <id>.meta.json  — chunks them
(sentence-packed ~500 tokens), embeds via Ollama bge-m3 (1024d, the gateway's
model), and upserts into  PersistentClient(CORPORA_DIR/<corpus>) collection
<corpus>  with the doc's provenance metadata on every chunk. Deterministic chunk
ids (sha1(source|doc|idx)) make re-runs idempotent. Processed pairs move to
staging/.done/.

    pds-ingest-embed.py --corpus <name> [--staging <dir>]
"""
from __future__ import annotations
import argparse, hashlib, json, os, re, sys, urllib.request
from pathlib import Path

CORPORA_DIR = Path(os.environ.get("PDS_CORPORA_DIR", "/var/lib/pseudodragonswarm/corpora"))
OLLAMA      = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
EMBED_MODEL = os.environ.get("RAG_EMBED_MODEL", "bge-m3")
TARGET_TOKENS, OVERLAP, BATCH = 500, 100, 32

def n_tokens(s): return int(len(s.split()) * 1.3) + 1

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")

def sentence_pack(text, target=TARGET_TOKENS, overlap=OVERLAP):
    sents, chunks, cur, cur_n = _SENT.split(text.strip()), [], [], 0
    for s in sents:
        t = n_tokens(s)
        if cur and cur_n + t > target:
            chunks.append(" ".join(cur))
            # keep a tail of ~overlap tokens for continuity
            tail, tn = [], 0
            for x in reversed(cur):
                tn += n_tokens(x); tail.insert(0, x)
                if tn >= overlap: break
            cur, cur_n = tail, tn
        cur.append(s); cur_n += t
    if cur: chunks.append(" ".join(cur))
    return [c for c in chunks if c.strip()]

def embed(texts):
    req = urllib.request.Request(
        f"{OLLAMA}/api/embed", method="POST",
        data=json.dumps({"model": EMBED_MODEL, "input": texts}).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.load(r)["embeddings"]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--staging")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9_-]{1,40}", a.corpus):
        sys.exit(f"bad corpus name: {a.corpus}")
    staging = Path(a.staging or CORPORA_DIR / ".ingest" / "staging" / a.corpus)
    docs = sorted(staging.glob("*.txt"))
    if not docs:
        print("nothing staged"); return
    import chromadb
    col = chromadb.PersistentClient(path=str(CORPORA_DIR / a.corpus)).get_or_create_collection(
        a.corpus, metadata={"hnsw:space": "cosine"})
    done = staging / ".done"; done.mkdir(exist_ok=True)
    total = 0
    for txt in docs:
        meta_p = txt.with_suffix(".meta.json")
        meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
        doc_id = meta.get("doc_id") or txt.stem
        source = meta.get("source", "ingest")
        base = {k: v for k, v in meta.items() if isinstance(v, (str, int, float, bool))}
        chunks = sentence_pack(txt.read_text(errors="replace"))
        for i in range(0, len(chunks), BATCH):
            batch = chunks[i:i+BATCH]
            ids  = [hashlib.sha1(f"{source}|{doc_id}|{i+j}".encode()).hexdigest()[:16]
                    for j in range(len(batch))]
            metas = [dict(base, chunk=i+j) for j in range(len(batch))]
            col.upsert(ids=ids, documents=batch, embeddings=embed(batch), metadatas=metas)
        total += len(chunks)
        txt.rename(done / txt.name)
        if meta_p.exists(): meta_p.rename(done / meta_p.name)
        print(f"embedded {txt.name}: {len(chunks)} chunks -> {a.corpus}")
    print(f"done: {total} chunks into '{a.corpus}' ({col.count()} total in collection)")

if __name__ == "__main__":
    main()
