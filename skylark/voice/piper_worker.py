import argparse
import json
import subprocess
import sys
import time
from collections.abc import Iterator
from typing import Any

from piper_tts import PiperVoice, SynthesisConfig

SENTENCE_SILENCE_SECONDS = 0.10
GAP_SECONDS = 0.08
BYTES_PER_SAMPLE = 2


class Playback:
    def __init__(self, sample_rate: int, volume: float) -> None:
        self.bytes_per_second = sample_rate * BYTES_PER_SAMPLE
        self.gap = bytes(int(sample_rate * GAP_SECONDS) * BYTES_PER_SAMPLE)
        self.written = 0
        self.stopped = False
        self.player = subprocess.Popen(
            [
                *("pw-cat", "--playback", "--raw", "--media-role", "Assistant"),
                *("--rate", str(sample_rate), "--channels", "1", "--format", "s16"),
                *(f"--volume={volume:.4f}", "-"),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    @property
    def seconds(self) -> float:
        return round(self.written / self.bytes_per_second, 2)

    def play(self, sentence: bytes) -> None:
        sound = self.gap + sentence if self.written else sentence
        try:
            self.player.stdin.write(sound)
            self.player.stdin.flush()
            self.written += len(sound)
        except OSError:
            self.stopped = True

    def finish(self) -> None:
        try:
            self.player.stdin.close()
        except OSError:
            self.stopped = True
        if self.player.wait() != 0:
            self.stopped = True

    def abort(self) -> None:
        if self.player.poll() is None:
            self.player.terminate()


class Reader:
    def __init__(self, voice: PiperVoice) -> None:
        self.voice = voice

    def read(self, request: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        playback, first_ms = None, 0
        try:
            for sentence in self._sentences(request):
                if playback is None:
                    first_ms = milliseconds_since(started)
                    playback = Playback(sentence.sample_rate, request["volume"])
                    pid = playback.player.pid
                    send({"id": request["id"], "event": "playing", "pid": pid, "first_ms": first_ms})
                playback.play(sentence.audio_int16_bytes)
                if playback.stopped:
                    break
            if playback:
                playback.finish()
        except Exception as error:
            if playback:
                playback.abort()
            return {
                "id": request.get("id"),
                "ok": False,
                "error": f"{type(error).__name__}: {error}",
                "ms": milliseconds_since(started),
            }
        return {
            "id": request["id"],
            "ok": True,
            "first_ms": first_ms,
            "ms": milliseconds_since(started),
            "seconds": playback.seconds if playback else 0.0,
            "stopped": bool(playback and playback.stopped),
        }

    def _sentences(self, request: dict[str, Any]) -> Iterator[Any]:
        pace = SynthesisConfig(
            length_scale=request["length_scale"], sentence_silence=SENTENCE_SILENCE_SECONDS
        )
        sentences = self.voice.synthesize(request["text"], syn_config=pace)
        return (sentence for sentence in sentences if sentence.audio_int16_bytes)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True)
    voice_file = parser.parse_args().voice
    started = time.monotonic()
    reader = Reader(PiperVoice.load(voice_file))
    send({"event": "ready", "load_s": round(time.monotonic() - started, 2)})
    for request in requests():
        if request.get("cmd") == "quit":
            break
        send(reader.read(request))


def requests() -> Iterator[dict[str, Any]]:
    for line in sys.stdin:
        try:
            yield json.loads(line)
        except ValueError:
            continue


def milliseconds_since(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
