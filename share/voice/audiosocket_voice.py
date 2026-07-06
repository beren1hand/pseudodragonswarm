#!/usr/bin/env python3
"""audiosocket_voice — call the swarm over Tailscale and talk to Jane.

Steve dials a SIP softphone (Linphone) -> Asterisk (host, Tailscale-bound) ->
the dialplan runs AudioSocket(<uuid>,127.0.0.1:9092) -> this service. It bridges
the call's audio into the SAME brain as the local mic sidecar, EXCEPT the call
itself is the routing decision: every call goes straight to ONE bot (Jane), so
there is no "okay nabu" wake word and no Nabu routing step — the dialplan picked
the bot. Otherwise it's the local conversation UX: a cue beep opens your floor,
you talk, you say "over", a cue beep closes it, the bot replies in its voice,
repeat — until you hang up.

Flow per turn:
    [start cue beep down the call]  -> your floor is open
      -> capture call audio until you say "over" (+ a pause; NO VAD)
        -> [stop cue beep] -> Whisper STT
          -> pds-nexus-voice voice.sock with bot=<CALL_BOT> (skip Nabu)
            -> nexus injects into the bot's live session, streams the reply
              -> openedai-speech TTS in the bot's voice -> back down the call

Reuses voice_sidecar VERBATIM for the brain (transcribe / dispatch / "over"
terminator); only the two audio ends differ (AudioSocket PCM instead of mic +
speakers) and the routing is pinned to one bot.

AudioSocket frame = [1B type][2B length BE][payload]:
  0x00 terminate . 0x01 uuid(16B) . 0x03 error . 0x10 audio (8kHz slin 16-bit mono, 20ms)

Runs as beren1hand from the jane_voice_bridge venv; listens on 127.0.0.1:9092.
Lives beside voice_sidecar.py so it imports the CURRENT (nexus-wired) sidecar.
"""
import asyncio
import audioop
import json
import math
import os
import struct
import subprocess
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from voice_sidecar import (                                          # noqa: E402
    transcribe_frames, _open_dispatch,
    _rms, _is_turn_end, _strip_end_word,
    TTS_URL, DEFAULT_VOICE,
    PAUSE_SECONDS, MAX_TURN_SECONDS, INITIAL_SILENCE_GIVEUP,
    CONVO_END,
)

LISTEN_HOST = os.environ.get("PD_AUDIOSOCKET_HOST", "127.0.0.1")
LISTEN_PORT = int(os.environ.get("PD_AUDIOSOCKET_PORT", "9092"))

# The call IS the routing decision: every call goes straight to this bot, no Nabu.
CALL_BOT = os.environ.get("PD_CALL_BOT", "jane")
# Telephony (8kHz slin) has its OWN noise floor — independent of the mic's
# PD_SILENCE_RMS (which is tuned for the room + fans). Tune after the first call.
CALL_SILENCE_RMS = int(os.environ.get("PD_CALL_SILENCE_RMS", "1500"))

CALL_RATE, STT_RATE = 8000, 16000          # AudioSocket=8kHz slin; Whisper=16kHz
FRAME_BYTES = 320                          # 20ms of 8kHz 16-bit mono
T_TERMINATE, T_UUID, T_ERROR, T_AUDIO = 0x00, 0x01, 0x03, 0x10


def _mkframe(ftype, payload=b""):
    return bytes([ftype]) + len(payload).to_bytes(2, "big") + payload


async def _read_frame(reader):
    hdr = await reader.readexactly(3)
    n = int.from_bytes(hdr[1:3], "big")
    return hdr[0], (await reader.readexactly(n) if n else b"")


def _stt_pcm(buf):
    """8kHz capture buffer -> 16kHz PCM for Whisper."""
    out, _ = audioop.ratecv(bytes(buf), 2, 1, CALL_RATE, STT_RATE, None)
    return out


def _tone_pcm(segments, amp=0.22, fade_ms=8):
    """Synthesize cue beeps as raw 8kHz s16le mono PCM. `segments` = list of
    (freq_hz, dur_s); a short fade per tone avoids clicks. These ARE the
    "beeps" — the call-audio equivalent of the local pds-cue bip-boop."""
    out = bytearray()
    fade = max(1, int(CALL_RATE * fade_ms / 1000))
    for freq, dur in segments:
        n = int(CALL_RATE * dur)
        for i in range(n):
            g = 1.0
            if i < fade:
                g = i / fade
            elif i > n - fade:
                g = max(0.0, (n - i) / fade)
            out += struct.pack("<h", int(amp * 32767 * g * math.sin(2 * math.pi * freq * i / CALL_RATE)))
    return bytes(out)


# Rising "bee-boop" = your floor is open; falling "boo-beep" = got it (mirrors local).
START_CUE_PCM = _tone_pcm([(600, 0.10), (860, 0.10)])
STOP_CUE_PCM = _tone_pcm([(860, 0.10), (600, 0.10)])


def _tts_call_pcm(text, voice):
    """openedai-speech (mp3) -> raw 8kHz s16le mono, ready for AudioSocket."""
    if not text:
        return b""
    body = json.dumps({"model": "tts-1", "input": text, "voice": voice}).encode()
    req = urllib.request.Request(TTS_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        mp3 = resp.read()
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0",
                        "-f", "s16le", "-ar", str(CALL_RATE), "-ac", "1", "pipe:1"],
                       input=mp3, capture_output=True)
    return p.stdout


async def _stream_pcm(writer, st, pcm):
    """Stream raw 8kHz PCM into the call as paced 20ms AudioSocket frames."""
    for i in range(0, len(pcm), FRAME_BYTES):
        if st["hangup"]:
            return
        chunk = pcm[i:i + FRAME_BYTES]
        if len(chunk) < FRAME_BYTES:
            chunk += b"\x00" * (FRAME_BYTES - len(chunk))
        writer.write(_mkframe(T_AUDIO, chunk))
        await writer.drain()
        await asyncio.sleep(0.02)


async def _say(writer, st, text, voice=DEFAULT_VOICE):
    pcm = await asyncio.to_thread(_tts_call_pcm, text, voice)
    await _stream_pcm(writer, st, pcm)


async def _cue(writer, st, kind):
    """Play a cue beep into the call ('start' = floor open, 'stop' = got it)."""
    await _stream_pcm(writer, st, START_CUE_PCM if kind == "start" else STOP_CUE_PCM)


async def _route_into_call(writer, st, transcript):
    """Dispatch straight to CALL_BOT via nexus-voice (bot=, skip Nabu), stream
    the reply chunks, speak each into the call. Mirrors the chunk/done protocol."""
    try:
        rdr, wtr = await _open_dispatch(transcript, bot=CALL_BOT)
    except Exception:
        await _say(writer, st, f"I couldn't reach {CALL_BOT}.")
        return
    spoke = False
    try:
        while not st["hangup"]:
            line = await rdr.readline()
            if not line:
                break
            try:
                msg = json.loads(line.decode())
            except Exception:
                continue
            if msg.get("done"):
                break
            chunk = msg.get("chunk")
            if chunk:
                spoke = True
                print(f"  {msg.get('voice')}: {chunk[:120]}", flush=True)
                await _say(writer, st, chunk, msg.get("voice") or DEFAULT_VOICE)
    finally:
        wtr.close()
        try:
            await wtr.wait_closed()
        except Exception:
            pass
    if not spoke:
        await _say(writer, st, f"{CALL_BOT.capitalize()} didn't answer.")


async def _handle_call(reader, writer):
    print(f"[call] connected {writer.get_extra_info('peername')} -> {CALL_BOT}", flush=True)
    buf = bytearray()
    st = {"spoke": False, "fresh": False, "silence": 0.0, "hangup": False}

    async def rx():
        try:
            while not st["hangup"]:
                ftype, payload = await _read_frame(reader)
                if ftype == T_TERMINATE:
                    break
                if ftype == T_AUDIO and payload:
                    buf.extend(payload)
                    if _rms(payload) >= CALL_SILENCE_RMS:
                        st["spoke"] = st["fresh"] = True
                        st["silence"] = 0.0
                    else:
                        st["silence"] += len(payload) / 2 / CALL_RATE
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            st["hangup"] = True

    rxt = asyncio.create_task(rx())
    loop = asyncio.get_running_loop()

    def reset():
        buf.clear()
        st["spoke"] = st["fresh"] = False
        st["silence"] = 0.0

    try:
        while not st["hangup"]:
            await _cue(writer, st, "start")        # your floor is open (beep)
            reset()                                # capture only what you say after the cue
            # --- capture one turn: end on "over" + pause (NO VAD) ---
            started = loop.time()
            transcript = None
            while not st["hangup"]:
                await asyncio.sleep(0.1)
                elapsed = loop.time() - started
                if not st["spoke"]:
                    if elapsed > INITIAL_SILENCE_GIVEUP:
                        st["hangup"] = True        # dead air -> drop the call
                    continue
                if elapsed > MAX_TURN_SECONDS:
                    transcript = _strip_end_word(await transcribe_frames(_stt_pcm(buf)))
                    break
                if st["fresh"] and st["silence"] >= PAUSE_SECONDS:
                    st["fresh"] = False
                    text = await transcribe_frames(_stt_pcm(buf))
                    if _is_turn_end(text):
                        transcript = _strip_end_word(text)
                        break
            if st["hangup"] or not transcript:
                break
            await _cue(writer, st, "stop")         # got it (beep)
            print(f"  you: {transcript}", flush=True)
            low = transcript.lower().strip().rstrip(".!?,")
            if any(low.endswith(p) for p in CONVO_END):
                await _say(writer, st, "Over and out.", DEFAULT_VOICE)
                break
            await _route_into_call(writer, st, transcript)
            reset()
    finally:
        st["hangup"] = True
        rxt.cancel()
        try:
            await rxt
        except BaseException:
            pass
        try:
            writer.write(_mkframe(T_TERMINATE))
            await writer.drain()
        except Exception:
            pass
        writer.close()
        print("[call] ended", flush=True)


async def main():
    server = await asyncio.start_server(_handle_call, LISTEN_HOST, LISTEN_PORT)
    print(f"audiosocket_voice up on {LISTEN_HOST}:{LISTEN_PORT} -> bot={CALL_BOT} "
          f"(call-silence-rms={CALL_SILENCE_RMS}); cues+'over', no Nabu.", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
