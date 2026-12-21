"""Piper TTS worker: loads one voice once and streams sentence-by-sentence audio via pw-cat.

Runs in ~/.local/share/dyktafon/tts/piper-venv. JSON lines on stdin/stdout:
  -> {"id": 1, "text": "...", "length_scale": 0.5, "volume": 0.10}
  <- {"id": 1, "event": "playing", "pid": 12345, "first_ms": 48}
  <- {"id": 1, "ok": true, "ms": 140, "first_ms": 48, "seconds": 4.2, "stopped": false}
Legacy WAV mode (when "out" is given instead of streaming):
  -> {"id": 1, "text": "...", "out": "/run/user/1000/dyktafon/tts-1.wav", "length_scale": 0.5}
  <- {"id": 1, "ok": true, "ms": 180, "seconds": 4.2}
At start: <- {"event": "ready", "load_s": 0.31}
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import warnings
import wave

warnings.filterwarnings("ignore")


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def stream_play(voice, req: dict, pw_cat: str) -> dict:
    from piper import SynthesisConfig

    t0 = time.monotonic()
    cfg = SynthesisConfig(length_scale=float(req.get("length_scale", 1.0)), sentence_silence=0.10)
    vol = float(req.get("volume", 0.10))
    rid = req.get("id")
    proc: subprocess.Popen | None = None
    first_ms: int | None = None
    total_bytes = 0
    sample_rate = 22050
    stopped = False
    gap = b""
    try:
        for i, chunk in enumerate(voice.synthesize(req["text"], syn_config=cfg)):
            pcm = chunk.audio_int16_bytes
            if not pcm:
                continue
            if proc is None:
                sample_rate = int(chunk.sample_rate)
                gap = b"\x00" * (int(sample_rate * 0.08) * 2)
                first_ms = round((time.monotonic() - t0) * 1000)
                proc = subprocess.Popen(
                    [
                        pw_cat, "--playback", "--raw",
                        "--rate", str(sample_rate), "--channels", "1", "--format", "s16",
                        "--media-role", "Assistant", f"--volume={vol:.4f}", "-",
                    ],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                emit({"id": rid, "event": "playing", "pid": proc.pid, "first_ms": first_ms})
            assert proc.stdin is not None
            try:
                if i > 0 and gap:
                    proc.stdin.write(gap)
                    total_bytes += len(gap)
                proc.stdin.write(pcm)
                proc.stdin.flush()
                total_bytes += len(pcm)
            except (BrokenPipeError, OSError):
                stopped = True
                break
        if proc is not None:
            if proc.stdin:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            rc = proc.wait()
            if rc != 0:
                stopped = True
    except Exception as e:  # noqa: BLE001
        if proc is not None and proc.poll() is None:
            proc.terminate()
        return {"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}",
                "ms": round((time.monotonic() - t0) * 1000)}
    seconds = total_bytes / (sample_rate * 2) if sample_rate else 0.0
    return {
        "id": rid,
        "ok": True,
        "first_ms": first_ms or 0,
        "ms": round((time.monotonic() - t0) * 1000),
        "seconds": round(seconds, 2),
        "stopped": stopped,
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--voice", required=True)
    args = p.parse_args()
    from piper import PiperVoice, SynthesisConfig

    pw_cat = shutil.which("pw-cat")
    t = time.monotonic()
    voice = PiperVoice.load(args.voice)
    emit({"event": "ready", "load_s": round(time.monotonic() - t, 2), "streaming": bool(pw_cat)})
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if req.get("cmd") == "quit":
            break
        if pw_cat and not req.get("out"):
            emit(stream_play(voice, req, pw_cat))
            continue
        t = time.monotonic()
        try:
            cfg = SynthesisConfig(length_scale=float(req.get("length_scale", 1.0)), sentence_silence=0.10)
            with wave.open(req["out"], "wb") as wf:
                voice.synthesize_wav(req["text"], wf, syn_config=cfg)
            with wave.open(req["out"]) as wf:
                seconds = wf.getnframes() / wf.getframerate()
            out = {"id": req.get("id"), "ok": True, "seconds": round(seconds, 2)}
        except Exception as e:  # noqa: BLE001
            out = {"id": req.get("id"), "ok": False, "error": f"{type(e).__name__}: {e}"}
        out["ms"] = round((time.monotonic() - t) * 1000)
        emit(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
