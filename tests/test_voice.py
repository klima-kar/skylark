import sys
import threading
import time
import unittest

from skylark.voice import speaker
from skylark.voice.speech_text import first_paragraph, plain_speech
from tests.temporary import InTemporaryFolder, wait_until

FAKE_PIPER = """#!{python}
import json, subprocess, sys
def send(message):
    print(json.dumps(message), flush=True)
send({{"event": "ready", "load_s": 0.1}})
for line in sys.stdin:
    request = json.loads(line)
    if request.get("cmd") == "quit":
        break
    if "crash" in request["text"]:
        sys.exit(1)
    player = subprocess.Popen(["sleep", "10" if "long" in request["text"] else "0"])
    send({{"id": request["id"], "event": "playing", "pid": player.pid, "first_ms": 1}})
    stopped = player.wait() != 0
    send({{"id": request["id"], "ok": True, "first_ms": 1, "ms": 2, "seconds": 0.1, "stopped": stopped}})
"""


class SpokenText(unittest.TestCase):
    def test_leaves_only_what_can_be_said(self) -> None:
        text = "## Done\n- see [the page](https://a.example/b), `x`\n```\ncode\n```\nin ~/Code/skylark/a.py ."
        self.assertEqual(plain_speech(text), "Done see the page, x in.")
        self.assertEqual(plain_speech("id 123e4567-e89b-12d3-a456-426614174000, ok"), "id, ok")

    def test_the_first_paragraph_in_whole_sentences(self) -> None:
        self.assertEqual(first_paragraph("One. Two.\n\nThree."), "One. Two.")
        self.assertEqual(first_paragraph("A first sentence. Another one here", 25), "A first sentence.")
        self.assertEqual(first_paragraph("word " * 10, 22), "word word word word…")


class Speaking(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.replace(speaker, "STATE_DIR", self.folder)
        piper, voice = self.folder / "python", self.folder / "voice.onnx"
        piper.write_text(FAKE_PIPER.format(python=sys.executable))
        piper.chmod(0o755)
        voice.touch()
        self.speaker = speaker.Speaker(piper, voice)
        self.addCleanup(self.speaker.close)
        self.changes = []

    def say(self, text: str, **options) -> bool:
        return self.speaker.say(text, 1.0, lambda: self.changes.append(self.speaker.speaking), **options)

    def test_says_and_remembers(self) -> None:
        self.assertTrue(self.say("**Hello**"))
        self.assertEqual((self.changes, self.speaker.last_text), ([True, False], "Hello"))
        self.assertFalse(self.say("```code```"))

    def test_a_stop_silences_at_once_and_drops_what_waits(self) -> None:
        said = []
        threads = [
            threading.Thread(target=lambda: said.append(self.say("long one"))),
            threading.Thread(target=lambda: said.append(self.say("long two", after=True))),
        ]
        threads[0].start()
        self.assertTrue(wait_until(lambda: self.speaker.speaking))
        threads[1].start()
        time.sleep(0.05)
        self.speaker.stop()
        for thread in threads:
            thread.join(5)
        self.assertEqual((self.changes, sorted(said)), ([True, False], [False, True]))

    def test_a_dead_piper_is_started_again(self) -> None:
        with self.assertLogs("skylark.tts", "ERROR"):
            self.assertFalse(self.say("crash"))
        self.assertEqual(self.speaker.error, "Piper worker exited unexpectedly")
        self.assertTrue(self.say("Hello"))

    def test_the_volume_steps_sound_even(self) -> None:
        self.assertAlmostEqual(speaker.gain(0.6), 0.10, places=2)
        self.assertEqual((speaker.gain(1), speaker.gain(7), speaker.gain(-1)), (0.28, 0.28, 0))


if __name__ == "__main__":
    unittest.main()
