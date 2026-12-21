"""Piper TTS worker: loads one voice once and writes WAV files on request.

Runs in ~/.local/share/dyktafon/tts/piper-venv. JSON lines on stdin/stdout:
  -> {"id": 1, "text": "...", "out": "/run/user/1000/dyktafon/tts-1.wav", "length_scale": 0.5}
  <- {"id": 1, "ok": true, "ms": 180, "seconds": 4.2}
At start: <- {"event": "ready", "load_s": 0.4}
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
import wave

warnings.filterwarnings("ignore")


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--voice", required=True)
    args = p.parse_args()
    from piper import PiperVoice, SynthesisConfig

    t = time.monotonic()
    voice = PiperVoice.load(args.voice)
    sys.stdout.write(json.dumps({"event": "ready", "load_s": round(time.monotonic() - t, 2)}) + "\n")
    sys.stdout.flush()
    for line in sys.stdin:
        try:
            req = json.loads(line)
        except ValueError:
            continue
        if req.get("cmd") == "quit":
            break
        t = time.monotonic()
        try:
            cfg = SynthesisConfig(length_scale=float(req.get("length_scale", 1.0)), sentence_silence=0.12)
            with wave.open(req["out"], "wb") as wf:
                voice.synthesize_wav(req["text"], wf, syn_config=cfg)
            with wave.open(req["out"]) as wf:
                seconds = wf.getnframes() / wf.getframerate()
            out = {"id": req.get("id"), "ok": True, "seconds": round(seconds, 2)}
        except Exception as e:  # noqa: BLE001
            out = {"id": req.get("id"), "ok": False, "error": f"{type(e).__name__}: {e}"}
        out["ms"] = round((time.monotonic() - t) * 1000)
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
