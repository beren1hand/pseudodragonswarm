#!/usr/bin/env python3
"""voice_sidecar — the human's audio front-end for the voice channel.

Owns all audio (mic, wake word, cues, STT, TTS) and hands the routing
decision to the pseudodragon-router over a local unix socket. The router
(Topham, the conductor) runs Nabu, injects into the target bot's live
session, captures the reply, and returns {bot, voice, reply}; this sidecar
speaks it in that bot's voice.

Flow:
    "okay nabu" (openWakeWord :10400) → start cue → 8s record → stop cue
      → Whisper STT (:10300) → transcript
        → router voice socket  (Nabu routes + injects + captures)
          → [calm waiting cue every few seconds while the bot works]
            → TTS in the bot's voice (openedai-speech :8000) → speakers

Runs as the human's own user (owns the PipeWire/audio session). The router runs as
topham; the socket is group-pseudodragon so this can reach it.

    python voice_sidecar.py            # wake-loop (say "okay nabu …")
    python voice_sidecar.py --once     # one turn then exit
    python voice_sidecar.py --text "Marvin, what's the router?"   # skip audio-in, test dispatch+TTS
"""
import argparse
import array
import asyncio
import json
import os
import re
import subprocess
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.wake import Detect, Detection

# ── config (env-overridable) ──────────────────────────────────────────
WHISPER = ("localhost", 10300)
WAKE = ("localhost", 10400)
WAKE_WORD = os.environ.get("PD_WAKE_WORD", "okay_nabu")
TTS_URL = "http://localhost:8000/v1/audio/speech"
MIC = os.environ.get(
    "PD_MIC",
    "alsa_input.usb-C-Media_Electronics_Inc._USB_PnP_Sound_Device-00.analog-mono",
)
PD_CUE = os.environ.get("PD_CUE", "pds-cue")  # resolved on PATH unless overridden
RECORD_SECONDS = float(os.environ.get("PD_RECORD_SECONDS", "4"))
VOICE_SOCKET = os.environ.get(
    "PD_VOICE_SOCKET",
    "/run/pseudodragonswarm/voice.sock",
)
DEFAULT_VOICE = "nova"          # for router-level messages (no bot matched, etc.)
WAIT_CUE_FIRST = 2.5            # delay before the first waiting cue
WAIT_CUE_EVERY = 3.5           # then a calm cue this often until the reply lands
WAIT_VOLUME = float(os.environ.get("PD_WAIT_VOLUME", "0.3"))   # the ONE volume knob (0..1); paplay plays at full. ~1.0 = full-scale before clipping
EXIT_PHRASES = ("over and out", "goodbye", "good bye", "that's all", "thats all")

# --- conversation mode ("over" + pause terminator) ---
END_WORD = os.environ.get("PD_END_WORD", "over").lower()
PAUSE_SECONDS = float(os.environ.get("PD_PAUSE_SECONDS", "0.8"))   # trailing silence that triggers an end-check
SILENCE_RMS = int(os.environ.get("PD_SILENCE_RMS", "1500"))       # RMS below this = silence (raised for a loud talker in a noisy room)
MAX_TURN_SECONDS = float(os.environ.get("PD_MAX_TURN", "30"))     # safety cap on one turn
INITIAL_SILENCE_GIVEUP = float(os.environ.get("PD_GIVEUP", "8"))  # no speech at all this long → leave conversation
# Phrases that END the whole conversation (back to the "okay nabu" wake).
CONVO_END = ("over and out", "goodbye", "good bye", "that's all", "thats all",
             "never mind", "nevermind", "we're done", "were done")

_UID = os.getuid()
ENV = {**os.environ,
       "XDG_RUNTIME_DIR": f"/run/user/{_UID}",
       "DBUS_SESSION_BUS_ADDRESS": f"unix:path=/run/user/{_UID}/bus"}


# ── audio primitives ──────────────────────────────────────────────────

def cue(which: str):
    subprocess.run([PD_CUE, which], env=ENV, check=False)


def play_signoff():
    """Two low tones (boop-boop) — the 'over and out' acknowledgment that the
    conversation has closed. Distinct from the start/stop cues."""
    for _ in range(2):
        proc = subprocess.run(
            ["ffmpeg", "-f", "lavfi", "-i", "sine=frequency=300:duration=0.16",
             "-af", f"volume={WAIT_VOLUME},afade=t=out:st=0.11:d=0.05", "-f", "wav", "-"],
            capture_output=True, env=ENV,
        )
        subprocess.run(["paplay", "--volume=65536"], input=proc.stdout, env=ENV, check=False)
        time.sleep(0.12)


def play_wait_tone():
    """A calm, soft low tone — the 'still working' heartbeat during a wait."""
    proc = subprocess.run(
        ["ffmpeg", "-f", "lavfi", "-i", "sine=frequency=320:duration=0.18",
         "-af", f"volume={WAIT_VOLUME},afade=t=out:st=0.12:d=0.06", "-f", "wav", "-"],
        capture_output=True, env=ENV,
    )
    subprocess.run(["paplay", "--volume=65536"], input=proc.stdout, env=ENV, check=False)


def record() -> Path:
    """Fixed-duration capture — speak after the start cue; predictable, no VAD."""
    wav = Path(tempfile.mkstemp(suffix=".wav", prefix="pdv-")[1])
    proc = subprocess.Popen(
        ["parecord", f"--device={MIC}", "--format=s16le", "--rate=16000",
         "--channels=1", "--file-format=wav", str(wav)], env=ENV)
    time.sleep(RECORD_SECONDS)
    proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
    return wav


async def transcribe_frames(frames: bytes, rate: int = 16000,
                            width: int = 2, ch: int = 1) -> str:
    """Transcribe raw PCM frames via wyoming-whisper (no file needed)."""
    async with AsyncTcpClient(*WHISPER) as c:
        await c.write_event(Transcribe(language="en").event())
        await c.write_event(AudioStart(rate=rate, width=width, channels=ch).event())
        for i in range(0, len(frames), 1024):
            await c.write_event(AudioChunk(rate=rate, width=width, channels=ch,
                                           audio=frames[i:i + 1024]).event())
        await c.write_event(AudioStop().event())
        while True:
            ev = await c.read_event()
            if ev is None:
                return ""
            if Transcript.is_type(ev.type):
                return (Transcript.from_event(ev).text or "").strip()


async def transcribe(wav: Path) -> str:
    with wave.open(str(wav), "rb") as wf:
        rate, width, ch = wf.getframerate(), wf.getsampwidth(), wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    return await transcribe_frames(frames, rate, width, ch)


def _rms(chunk: bytes) -> int:
    """RMS amplitude of a 16-bit PCM chunk (cheap silence vs speech signal)."""
    a = array.array("h")
    a.frombytes(chunk)
    if not a:
        return 0
    return int((sum(x * x for x in a) / len(a)) ** 0.5)


def _is_turn_end(text: str) -> bool:
    """End-of-turn iff the transcript's last word is the END_WORD ('over'),
    or it ends with a conversation-ending phrase ('over and out', etc.)."""
    words = re.findall(r"[a-z']+", text.lower())
    if words and words[-1] == END_WORD:
        return True
    low = text.lower().strip().rstrip(".!?,")
    return any(low.endswith(p) for p in CONVO_END)


def _strip_end_word(text: str) -> str:
    """Remove a single trailing END_WORD ('over') + surrounding punctuation.
    Leaves conversation-ending phrases ('over and out') intact for detection."""
    return re.sub(rf"[\s,.!?]*\b{re.escape(END_WORD)}\b[\s,.!?]*$", "",
                  text, flags=re.IGNORECASE).strip()


def speak(text: str, voice: str):
    if not text:
        return
    body = json.dumps({"model": "tts-1", "input": text, "voice": voice}).encode()
    req = urllib.request.Request(TTS_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    mp3 = Path(tempfile.mkstemp(suffix=".mp3", prefix="pdv-out-")[1])
    with urllib.request.urlopen(req, timeout=60) as resp:
        mp3.write_bytes(resp.read())
    wav = mp3.with_suffix(".wav")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3),
                    "-f", "wav", str(wav)], check=True)
    subprocess.run(["paplay", str(wav)], env=ENV, check=False)
    for f in (mp3, wav):
        try:
            f.unlink()
        except OSError:
            pass


async def wait_for_wake() -> bool:
    proc = subprocess.Popen(
        ["parecord", f"--device={MIC}", "--format=s16le", "--rate=16000",
         "--channels=1", "--raw"], stdout=subprocess.PIPE, env=ENV)
    try:
        async with AsyncTcpClient(*WAKE) as c:
            await c.write_event(Detect(names=[WAKE_WORD]).event())
            await c.write_event(AudioStart(rate=16000, width=2, channels=1).event())

            async def feed():
                while True:
                    data = await asyncio.to_thread(proc.stdout.read, 3200)
                    if not data:
                        return
                    try:
                        await c.write_event(AudioChunk(
                            rate=16000, width=2, channels=1, audio=data).event())
                    except Exception:
                        return
            ft = asyncio.create_task(feed())
            try:
                while True:
                    ev = await c.read_event()
                    if ev is None:
                        return False
                    if Detection.is_type(ev.type):
                        return True
            finally:
                ft.cancel()
                # CancelledError is a BaseException — must be caught explicitly
                # or it escapes and kills the loop after a detection (Heph's bug).
                try:
                    await ft
                except (asyncio.CancelledError, Exception):
                    pass
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


# ── conversation capture: continuous, ends on "over" + pause ──────────

async def capture_until_over() -> str:
    """Continuous capture for a conversation turn. bip-boop when you may
    talk; the mic records nonstop while a background reader appends audio.
    On each ~PAUSE_SECONDS gap, snapshot-transcribe and check the tail: if
    it ends with 'over' (or a conversation-ender), stop and boop-bip. The
    recording never pauses for the check — the reader keeps filling the
    buffer while Whisper looks at a copy. Returns the transcript (trailing
    'over' stripped), or '' if you never spoke."""
    await asyncio.to_thread(cue, "start")             # bb: your floor is open
    proc = subprocess.Popen(
        ["parecord", f"--device={MIC}", "--format=s16le", "--rate=16000",
         "--channels=1", "--raw"], stdout=subprocess.PIPE, env=ENV)
    buf = bytearray()
    st = {"spoke": False, "silence": 0.0, "fresh_speech": False, "stop": False}

    async def reader():
        while not st["stop"]:
            data = await asyncio.to_thread(proc.stdout.read, 3200)  # 100ms
            if not data:
                st["stop"] = True
                break
            buf.extend(data)
            if _rms(data) >= SILENCE_RMS:
                st["spoke"] = True
                st["fresh_speech"] = True
                st["silence"] = 0.0
            else:
                st["silence"] += len(data) / 2 / 16000.0

    rt = asyncio.create_task(reader())
    started = time.monotonic()
    final = ""
    try:
        while not st["stop"]:
            await asyncio.sleep(0.1)
            elapsed = time.monotonic() - started
            if not st["spoke"]:
                if elapsed > INITIAL_SILENCE_GIVEUP:
                    break                                  # you never spoke
                continue
            if elapsed > MAX_TURN_SECONDS:                 # safety cap
                final = _strip_end_word(await transcribe_frames(bytes(buf)))
                break
            # a pause after speech → check the tail for the end signal
            if st["fresh_speech"] and st["silence"] >= PAUSE_SECONDS:
                st["fresh_speech"] = False
                text = await transcribe_frames(bytes(buf))  # snapshot; reader keeps filling buf
                if _is_turn_end(text):
                    final = _strip_end_word(text)
                    break
                # not done — keep listening; this snapshot is discarded
    finally:
        st["stop"] = True
        rt.cancel()
        try:
            await rt
        except (asyncio.CancelledError, Exception):
            pass
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
        await asyncio.to_thread(cue, "stop")              # bb: decided you're done
    return final.strip()


# ── router dispatch (over the unix socket) ────────────────────────────

async def _open_dispatch(transcript: str, bot: str | None = None):
    """Open the router voice socket and send the request; return (reader,
    writer) so the caller can stream the chunked reply."""
    reader, writer = await asyncio.open_unix_connection(path=VOICE_SOCKET)
    payload = {"transcript": transcript}
    if bot:
        payload["bot"] = bot   # conversation mode: straight to this bot, skip Nabu
    writer.write((json.dumps(payload) + "\n").encode())
    await writer.drain()
    return reader, writer


async def _waiting_cue_loop():
    """Calm 'still working' heartbeat until cancelled."""
    try:
        await asyncio.sleep(WAIT_CUE_FIRST)
        while True:
            await asyncio.to_thread(play_wait_tone)
            await asyncio.sleep(WAIT_CUE_EVERY)
    except asyncio.CancelledError:
        return


async def _dispatch_and_speak(transcript: str, bot: str | None = None) -> list[str]:
    """Stream the reply from the router: speak each chunk as it arrives (the
    bot's status-so-far on every >1s gap; closer blocks arrive pre-batched),
    with the calm waiting cue playing in the gaps between chunks. Returns the
    bot names that answered."""
    try:
        reader, writer = await _open_dispatch(transcript, bot)
    except Exception:
        await _speak_bracketed("I couldn't reach the router.", DEFAULT_VOICE)
        return []
    wait_task = asyncio.create_task(_waiting_cue_loop())

    async def stop_cue():
        nonlocal wait_task
        if wait_task is not None:
            wait_task.cancel()
            try:
                await wait_task
            except (asyncio.CancelledError, Exception):
                pass
            wait_task = None

    bots: list[str] = []
    try:
        while True:
            line = await reader.readline()
            if not line:
                break
            try:
                msg = json.loads(line.decode())
            except Exception:
                continue
            if msg.get("done"):
                bots = msg.get("bots", []) or []
                break
            chunk = msg.get("chunk")
            if chunk:
                await stop_cue()                         # pause heartbeat to speak
                print(f"  speak ({msg.get('voice')}): {chunk[:120]}", flush=True)
                await _speak_bracketed(chunk, msg.get("voice") or DEFAULT_VOICE)
                wait_task = asyncio.create_task(_waiting_cue_loop())  # heartbeat in the next gap
    finally:
        await stop_cue()
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
    return bots


async def route_and_speak(transcript: str) -> list[str]:
    print(f"  you: {transcript}", flush=True)
    return await _dispatch_and_speak(transcript)


async def conversation_loop(bot_name: str):
    """After Nabu hands off to a single bot, stay in a back-and-forth: you
    talk (ended by 'over' + pause), it replies, repeat — no 'okay nabu'
    between turns. Leave on a conversation-ender, on silence, or timeout."""
    print(f"  [in conversation with {bot_name} — say 'over' to send, "
          f"'over and out' to leave]", flush=True)
    while True:
        transcript = await capture_until_over()
        if not transcript:
            print("  (silence — leaving conversation)", flush=True)
            await asyncio.to_thread(play_signoff)
            return
        print(f"  you→{bot_name}: {transcript}", flush=True)
        low = transcript.lower().strip().rstrip(".!?,")
        if any(low.endswith(p) or low == p for p in CONVO_END):
            # Over and out: send this last turn so the bot can say goodbye,
            # speak its reply, THEN the close tone and hang up.
            print("  (over and out — final reply, then close)", flush=True)
            await _dispatch_and_speak(transcript, bot=bot_name)
            await asyncio.to_thread(play_signoff)
            return
        await _dispatch_and_speak(transcript, bot=bot_name)


async def _speak_bracketed(text: str, voice: str):
    """Speak a bot reply. No cues — the bot's voice starting/stopping is a
    clear enough signal (Steve's call). Cues bracket only YOUR turn (the
    capture windows), so a bip-boop always means 'your floor is open.'"""
    await asyncio.to_thread(speak, text, voice)


async def one_turn() -> bool:
    """Returns False to stop the wake loop (exit phrase), True to continue."""
    await asyncio.to_thread(cue, "start")
    wav = await asyncio.to_thread(record)
    await asyncio.to_thread(cue, "stop")
    text = await transcribe(wav)
    try:
        wav.unlink()
    except OSError:
        pass
    if not text:
        print("  (no speech)", flush=True)
        return True
    if any(p in text.lower() for p in EXIT_PHRASES):
        await asyncio.to_thread(play_signoff)
        return False
    bots = await route_and_speak(text)
    # Single-bot handoff → drop into conversation mode with that bot.
    if len(bots) == 1:
        await conversation_loop(bots[0])
    return True


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="one turn then exit")
    ap.add_argument("--text", help="skip audio-in; dispatch this text (tests routing+TTS)")
    args = ap.parse_args()

    if args.text:
        await route_and_speak(args.text)
        return

    print(f"voice_sidecar up. wake='{WAKE_WORD.replace('_', ' ')}'. "
          f"socket={VOICE_SOCKET}. Say 'over and out' to stop.", flush=True)
    while True:
        if not await wait_for_wake():
            await asyncio.sleep(1)
            continue
        print("🔔 wake", flush=True)
        try:
            keep = await one_turn()
        except Exception as e:
            print(f"  turn failed: {e}", flush=True)
            keep = True
        if not keep or args.once:
            break
        await asyncio.sleep(1.0)
    print("(bye)", flush=True)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n(bye)")
