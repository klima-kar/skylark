"""Whisper worker: loads one faster-whisper model and transcribes clips on request.

Runs in two places with the same code: inside a ROCm container (GPU)
or in ``~/.local/share/dyktafon/venv`` (CPU). It is self-contained on purpose (stdlib +
faster-whisper + numpy): the container mounts only this file.

Protocol: JSON lines. Requests on stdin, replies on stdout, logs on stderr.
  -> {"id": 1, "audio": "/io/clip-1.f32", "context": "..."}   raw float32, 16 kHz mono;
     context = the text dictated just before (a phrase of the same recording), optional;
     "assistant": true = a command for the assistant: its own prompt and extra vocabulary
  <- {"id": 1, "text": "...", "secs": 3.2, "ms": 310, "dropped": null}
  -> {"cmd": "quit"}
At start, after the model is loaded and warmed up:
  <- {"event": "ready", "device": "cuda", "model": "...", "load_s": 1.8}
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
import unicodedata

SAMPLING_RATE = 16000

log = logging.getLogger("dyktafon.worker")

# WHY: Whisper invents subtitle credits and video outros over silence and breath; these are
# matched folded (lower case, no diacritics).
HALLUCINATIONS = (
    "subtitles by", "captioned by", "translated by", "amara.org", "thanks for watching",
    "thank you for watching", "napisy by", "napisy stworzone przez", "napisy pobrane z",
    "napisy wykonane", "wytfurnia", "wytwornia.pl", "jacek makarewicz", "zdjecia i montaz",
    "dzieki za ogladanie", "dziekuje za ogladanie", "dziekujemy za ogladanie",
    "do zobaczenia w kolejnym", "do zobaczenia w nastepnym", "w kolejnym odcinku",
    "w nastepnym odcinku", "subskrybuj", "zasubskrybowac", "kliknij dzwoneczek",
    "wszelkie prawa zastrzezone", "[muzyka]", "(muzyka)", "[cisza]", "(cisza)", "[music]",
)
NO_SPEECH_THRESHOLD = 0.6
LOGPROB_THRESHOLD = -1.0
COMPRESSION_RATIO_THRESHOLD = 2.4


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
    return "".join(c for c in text if not unicodedata.combining(c))


def is_hallucination(text: str) -> bool:
    folded = fold(text)
    return any(p in folded for p in HALLUCINATIONS)


def is_loop(text: str) -> bool:
    """The same 1-3 word group three times in a row."""
    words = re.sub(r"[^\w\s]", " ", text.lower()).split()
    for n in (1, 2, 3):
        for i in range(len(words) - 3 * n + 1):
            if words[i : i + n] == words[i + n : i + 2 * n] == words[i + 2 * n : i + 3 * n]:
                return True
    return False


class Worker:
    def __init__(self, args: argparse.Namespace) -> None:
        from faster_whisper import WhisperModel

        self.args = args
        t = time.monotonic()
        kwargs = {"cpu_threads": args.threads} if args.device == "cpu" else {}
        self.model = WhisperModel(args.model, device=args.device, compute_type=args.compute, **kwargs)
        self.language = None if args.language == "auto" else args.language
        self.hotwords = ", ".join(h for h in args.hotwords if h) or None
        self.warmup()
        self.load_s = round(time.monotonic() - t, 2)

    def warmup(self) -> None:
        import numpy as np
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        silence = np.zeros(SAMPLING_RATE // 2, dtype=np.float32)
        # Warm both Whisper HIP/CPU kernels and the Silero VAD ONNX session up front.
        get_speech_timestamps(silence, VadOptions(min_speech_duration_ms=200))
        list(self.model.transcribe(silence, language=self.language or "en", beam_size=1)[0])

    def prompt_for(self, context: str, assistant: bool = False) -> str | None:
        """The style hint plus the text just before this phrase, so the phrase continues it
        (casing, spelling of names). Whisper's prompt window is ~224 tokens: keep the tail."""
        context = context.strip()
        if len(context) > 300:
            tail = context[-300:]
            context = tail[tail.find(" ") + 1 :] if " " in tail else tail
        style, names = self.args.prompt, self.args.vocabulary
        if assistant:
            style, names = self.args.assistant_prompt or style, [*self.args.assistant_vocabulary, *names]
        vocab = ", ".join(v for v in names if v)
        return " ".join(x for x in (style, vocab + "." if vocab else "", context) if x) or None

    def transcribe(self, path: str, context: str = "", assistant: bool = False) -> dict:
        import numpy as np
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        audio = np.fromfile(path, dtype=np.float32)
        secs = round(audio.shape[0] / SAMPLING_RATE, 2)
        # WHY: a little silence on both sides helps Silero VAD and Whisper catch the very first/last word.
        pad = np.zeros(SAMPLING_RATE // 5, dtype=np.float32)
        padded = np.concatenate([pad, audio, pad])
        # WHY: run Silero VAD once (skipping both breath/click hallucinations and the redundant
        # second VAD pass faster-whisper would otherwise do when vad_filter=True).
        speech = get_speech_timestamps(
            padded,
            VadOptions(min_speech_duration_ms=200, min_silence_duration_ms=700, speech_pad_ms=400),
        )
        if not speech:
            return {"text": "", "secs": secs, "dropped": "no speech"}
        chunks = [padded[s["start"] : s["end"]] for s in speech]
        audio = np.concatenate(chunks)
        prompt = self.prompt_for(context, assistant)
        segments, info = self.model.transcribe(
            audio,
            language=self.language,
            beam_size=self.args.beam_size,
            hotwords=self.hotwords,
            initial_prompt=prompt,
            condition_on_previous_text=False,
            temperature=[0.0, 0.2, 0.4, 0.6],
            log_prob_threshold=LOGPROB_THRESHOLD,
            no_speech_threshold=NO_SPEECH_THRESHOLD,
            compression_ratio_threshold=COMPRESSION_RATIO_THRESHOLD,
            vad_filter=False,
            without_timestamps=True,
        )
        kept, dropped = [], []
        folded_prompt = fold(prompt or "")
        for s in segments:
            text = s.text.strip()
            if not text:
                continue
            if s.no_speech_prob > NO_SPEECH_THRESHOLD and s.avg_logprob < LOGPROB_THRESHOLD:
                dropped.append(f"silence: {text}")
            elif s.compression_ratio > COMPRESSION_RATIO_THRESHOLD or is_loop(text):
                dropped.append(f"loop: {text}")
            elif is_hallucination(text):
                dropped.append(f"hallucination: {text}")
            elif len(text) > 20 and fold(text).strip(" .") in folded_prompt:
                dropped.append(f"prompt echo: {text}")
            else:
                kept.append(text)
        text = re.sub(r"\s+", " ", " ".join(kept)).strip()
        return {
            "text": text,
            "secs": secs,
            "language": info.language,
            "dropped": "; ".join(dropped) or None,
        }


def reply(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--device", default="cpu")
    p.add_argument("--compute", default="int8")
    p.add_argument("--threads", type=int, default=8)
    p.add_argument("--language", default="pl")
    p.add_argument("--beam-size", type=int, default=5)
    p.add_argument("--prompt", default="")
    p.add_argument("--hotwords", nargs="*", default=[])
    # WHY: names listed in the prompt fixed "Cloud Code" -> "Claude Code" on the user's clips; the same
    # names as faster-whisper hotwords did not (bench 2026-12-21).
    p.add_argument("--vocabulary", nargs="*", default=[])
    p.add_argument("--assistant-prompt", default="")
    p.add_argument("--assistant-vocabulary", nargs="*", default=[])
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="worker: %(message)s")

    try:
        worker = Worker(args)
    except Exception as e:  # noqa: BLE001 - reported to the daemon, which falls back
        reply({"event": "error", "error": f"{type(e).__name__}: {e}"})
        return 1
    reply({"event": "ready", "device": args.device, "model": args.model, "load_s": worker.load_s})

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        if req.get("cmd") == "quit":
            break
        t = time.monotonic()
        try:
            out = worker.transcribe(req["audio"], req.get("context") or "", bool(req.get("assistant")))
        except Exception as e:  # noqa: BLE001
            out = {"text": "", "error": f"{type(e).__name__}: {e}"}
        out["id"] = req.get("id")
        out["ms"] = round((time.monotonic() - t) * 1000)
        reply(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
