#!/usr/bin/env python3
#% tool: pds-diarize.py
#% what: speaker-aware transcription (WhisperX + pyannote) — the diarizing half of the interview pipeline
#% kind: cli
#% owner: hephaestus
#% stage: blessed
"""pds-diarize — speaker-aware transcription (WhisperX + pyannote).

Rescued 2026-07-06 from the autosteve-rag interview pipeline
(transcribe_interviews.py) and generalized: audio file in, speaker-attributed
text out. Runs under the whisperx venv (/opt/pseudodragonswarm/venv/whisperx)
on the GPU. Diarization needs an HF token (pyannote models); without one it
degrades gracefully to a clean single-stream transcript and says so on stderr.

    pds-diarize.py <audio> <out.txt> [--stats <out.json>]
    (HF_TOKEN in env, or /etc/pseudodragonswarm/hf-token, root 0600)

Output: one line per speaker turn — "SPEAKER_00: …" — generic labels;
downstream (or a human) renames speakers. --stats writes per-speaker
word/turn/question counts so an interviewee-vs-host guess stays possible.
"""
from __future__ import annotations
import argparse, gc, json, os, sys
from pathlib import Path

DEVICE = os.environ.get("PDS_DIARIZE_DEVICE", "cuda")
MODEL  = os.environ.get("PDS_DIARIZE_MODEL", "large-v3")


def hf_token():
    tok = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN")
    if tok:
        return tok
    p = Path("/etc/pseudodragonswarm/hf-token")
    try:
        return p.read_text().strip() or None
    except OSError:
        return None


def merge_turns(segments):
    turns = []
    for s in segments:
        spk = s.get("speaker", "SPEAKER_UNK")
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        if turns and turns[-1]["speaker"] == spk:
            turns[-1]["text"] += " " + txt
        else:
            turns.append({"speaker": spk, "text": txt})
    return turns


def speaker_stats(turns):
    st = {}
    for t in turns:
        s = st.setdefault(t["speaker"], {"words": 0, "turns": 0, "questions": 0})
        w = t["text"].split()
        s["words"] += len(w); s["turns"] += 1; s["questions"] += t["text"].count("?")
    for s in st.values():
        s["words_per_turn"] = round(s["words"] / max(s["turns"], 1), 1)
        s["q_per_100w"] = round(100 * s["questions"] / max(s["words"], 1), 2)
    return st


def transcribe(audio_path, token):
    import torch, whisperx
    try:
        model = whisperx.load_model(MODEL, DEVICE, compute_type="float16", language="en")
    except Exception:
        model = whisperx.load_model(MODEL, DEVICE, compute_type="int8_float16", language="en")
    audio = whisperx.load_audio(str(audio_path))
    result = model.transcribe(audio, batch_size=8, language="en")
    del model; gc.collect(); torch.cuda.empty_cache()
    model_a, meta = whisperx.load_align_model(language_code="en", device=DEVICE)
    result = whisperx.align(result["segments"], model_a, meta, audio, DEVICE,
                            return_char_alignments=False)
    del model_a; gc.collect(); torch.cuda.empty_cache()
    diarized = False
    if token:
        try:
            try:
                from whisperx.diarize import DiarizationPipeline
            except Exception:
                from whisperx import DiarizationPipeline
            dia = DiarizationPipeline(token=token, device=DEVICE)
            dsegs = dia(audio)
            if isinstance(dsegs, tuple):
                dsegs = dsegs[0]
            result = whisperx.assign_word_speakers(dsegs, result)
            diarized = True
            del dia; gc.collect(); torch.cuda.empty_cache()
        except Exception as e:
            print(f"[pds-diarize] diarization failed ({e}) — single-stream", file=sys.stderr)
    else:
        print("[pds-diarize] no HF token — single-stream (no speaker split)", file=sys.stderr)
    return result["segments"], diarized


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("audio"); ap.add_argument("out")
    ap.add_argument("--stats")
    a = ap.parse_args()
    segs, diarized = transcribe(a.audio, hf_token())
    turns = merge_turns(segs)
    with open(a.out, "w") as f:
        if diarized:
            for t in turns:
                f.write(f"{t['speaker']}: {t['text']}\n\n")
        else:
            for t in turns:
                f.write(t["text"] + "\n")
    if a.stats:
        json.dump({"diarized": diarized, "speakers": speaker_stats(turns)},
                  open(a.stats, "w"), indent=2)
    print(f"[pds-diarize] {'diarized' if diarized else 'single-stream'}: "
          f"{len(turns)} turns -> {a.out}")


if __name__ == "__main__":
    main()
