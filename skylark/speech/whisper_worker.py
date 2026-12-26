import argparse
import json
import logging
import re
import sys
import time
import unicodedata
from collections.abc import Iterable, Iterator
from typing import Any

import numpy as np

SAMPLING_RATE = 16000
EDGE_PADDING_SECONDS = 0.2
PROMPT_CONTEXT_CHARACTERS = 300
SHORTEST_PROMPT_ECHO = 20
NO_SPEECH_THRESHOLD = 0.6
LOGPROB_THRESHOLD = -1.0
COMPRESSION_RATIO_THRESHOLD = 2.4


class Transcriber:
    def __init__(self, arguments: argparse.Namespace) -> None:
        from faster_whisper import WhisperModel

        started = time.monotonic()
        threads = {"cpu_threads": arguments.threads} if arguments.device == "cpu" else {}
        self.arguments = arguments
        self.model = WhisperModel(
            arguments.model, device=arguments.device, compute_type=arguments.compute, **threads
        )
        self.language = None if arguments.language == "auto" else arguments.language
        self.hotwords = joined(arguments.hotwords) or None
        self.hallucinations = [fold(phrase) for phrase in arguments.hallucinations]
        self._warm_up()
        self.load_seconds = round(time.monotonic() - started, 2)

    def transcribe(self, path: str, context: str, assistant: bool) -> dict[str, Any]:
        audio = np.fromfile(path, dtype=np.float32)
        result = {"text": "", "secs": round(audio.size / SAMPLING_RATE, 2)}
        speech = speech_only(audio)
        if speech is None:
            return {**result, "dropped": "no speech"}
        prompt = self._prompt(context, assistant)
        segments, info = self.model.transcribe(
            speech,
            language=self.language,
            beam_size=self.arguments.beam_size,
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
        text, dropped = sift(segments, prompt or "", self.hallucinations)
        return {**result, "text": text, "language": info.language, "dropped": "; ".join(dropped) or None}

    def _warm_up(self) -> None:
        silence = np.zeros(SAMPLING_RATE // 2, dtype=np.float32)
        speech_only(silence)
        if self.arguments.device == "cpu":
            return
        segments, _ = self.model.transcribe(silence, language=self.language or "en", beam_size=1)
        list(segments)

    def _prompt(self, context: str, assistant: bool) -> str | None:
        style, names = self.arguments.prompt, self.arguments.vocabulary
        if assistant:
            style = self.arguments.assistant_prompt or style
            names = [*self.arguments.assistant_vocabulary, *names]
        vocabulary = f"{joined(names)}." if any(names) else ""
        return " ".join(part for part in (style, vocabulary, recent(context)) if part) or None


def speech_only(audio: np.ndarray) -> np.ndarray | None:
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    padded = np.pad(audio, int(EDGE_PADDING_SECONDS * SAMPLING_RATE))
    options = VadOptions(min_speech_duration_ms=200, min_silence_duration_ms=700, speech_pad_ms=400)
    spans = get_speech_timestamps(padded, options)
    return np.concatenate([padded[span["start"] : span["end"]] for span in spans]) if spans else None


def recent(context: str) -> str:
    context = context.strip()
    if len(context) <= PROMPT_CONTEXT_CHARACTERS:
        return context
    tail = context[-PROMPT_CONTEXT_CHARACTERS:]
    return tail[tail.find(" ") + 1 :]


def sift(segments: Iterable[Any], prompt: str, hallucinations: list[str]) -> tuple[str, list[str]]:
    kept, dropped, folded_prompt = [], [], fold(prompt)
    for segment in segments:
        text = segment.text.strip()
        if not text:
            continue
        flaw = flaw_of(segment, text, folded_prompt, hallucinations)
        if flaw:
            dropped.append(f"{flaw}: {text}")
        else:
            kept.append(text)
    return re.sub(r"\s+", " ", " ".join(kept)).strip(), dropped


def flaw_of(segment: Any, text: str, folded_prompt: str, hallucinations: list[str]) -> str | None:
    folded = fold(text)
    if segment.no_speech_prob > NO_SPEECH_THRESHOLD and segment.avg_logprob < LOGPROB_THRESHOLD:
        return "silence"
    if segment.compression_ratio > COMPRESSION_RATIO_THRESHOLD or is_loop(text):
        return "loop"
    if any(phrase in folded for phrase in hallucinations):
        return "hallucination"
    if len(text) > SHORTEST_PROMPT_ECHO and folded.strip(" .") in folded_prompt:
        return "prompt echo"
    return None


def is_loop(text: str) -> bool:
    words = re.sub(r"[^\w\s]", " ", text.lower()).split()
    return any(
        words[start : start + size] * 3 == words[start : start + 3 * size]
        for size in (1, 2, 3)
        for start in range(len(words) - 3 * size + 1)
    )


def fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower().replace("ł", "l"))
    return "".join(character for character in decomposed if not unicodedata.combining(character))


def joined(words: list[str]) -> str:
    return ", ".join(word for word in words if word)


def main() -> int:
    arguments = parse_arguments()
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="worker: %(message)s")
    try:
        transcriber = Transcriber(arguments)
    except Exception as error:
        send({"event": "error", "error": described(error)})
        return 1
    send(
        {
            "event": "ready",
            "device": arguments.device,
            "model": arguments.model,
            "load_s": transcriber.load_seconds,
        }
    )
    for request in requests():
        if request.get("cmd") == "quit":
            break
        send(answer(transcriber, request))
    return 0


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--device", required=True)
    parser.add_argument("--compute", required=True)
    parser.add_argument("--language", required=True)
    parser.add_argument("--threads", type=int, default=0)
    parser.add_argument("--beam-size", type=int, default=1)
    for name in ("--prompt", "--assistant-prompt"):
        parser.add_argument(name, default="")
    for name in ("--hotwords", "--vocabulary", "--assistant-vocabulary", "--hallucinations"):
        parser.add_argument(name, nargs="*", default=[])
    return parser.parse_args()


def requests() -> Iterator[dict[str, Any]]:
    for line in sys.stdin:
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def answer(transcriber: Transcriber, request: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    try:
        result = transcriber.transcribe(
            request["audio"], request.get("context") or "", bool(request.get("assistant"))
        )
    except Exception as error:
        result = {"text": "", "error": described(error)}
    return {**result, "id": request.get("id"), "ms": round((time.monotonic() - started) * 1000)}


def described(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main())
