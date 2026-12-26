import unittest
from types import SimpleNamespace
from unittest import mock

from skylark.speech import whisper_worker


class Sifting(unittest.TestCase):
    def sift(self, text: str, prompt: str = "", **measured: float) -> tuple[str, list[str]]:
        sound = {"no_speech_prob": 0, "avg_logprob": 0, "compression_ratio": 1} | measured
        phrases = [whisper_worker.fold("Dziękuję za oglądanie"), "[music]"]
        return whisper_worker.sift([SimpleNamespace(text=text, **sound)], prompt, phrases)

    def test_what_was_said_stays(self) -> None:
        self.assertEqual(self.sift(" Open  the door. "), ("Open the door.", []))

    def test_what_whisper_made_up_goes(self) -> None:
        self.assertEqual(self.sift("Dziekuje za ogladanie!")[1], ["hallucination: Dziekuje za ogladanie!"])
        self.assertEqual(self.sift("no no no no")[1], ["loop: no no no no"])
        self.assertEqual(self.sift("a b c a b c a b c")[1], ["loop: a b c a b c a b c"])
        self.assertEqual(self.sift("Well", compression_ratio=3)[1], ["loop: Well"])
        self.assertEqual(self.sift("Well", no_speech_prob=0.7, avg_logprob=-2)[1], ["silence: Well"])
        style = "Dictated text with correct punctuation."
        self.assertEqual(self.sift(style, prompt=style)[1], [f"prompt echo: {style}"])

    def test_the_prompt_keeps_the_end_of_the_context_in_whole_words(self) -> None:
        context = "word " * 100
        self.assertTrue(whisper_worker.recent(context).startswith("word "))
        self.assertLessEqual(len(whisper_worker.recent(context)), 300)
        self.assertEqual(whisper_worker.recent(" short "), "short")

    def test_names_go_into_the_prompt_because_hotwords_did_not_fix_them(self) -> None:
        transcriber = object.__new__(whisper_worker.Transcriber)
        transcriber.arguments = SimpleNamespace(
            prompt="Style.", vocabulary=["Claude Code"], assistant_prompt="", assistant_vocabulary=["open"]
        )
        self.assertEqual(transcriber._prompt("before", assistant=False), "Style. Claude Code. before")
        self.assertEqual(transcriber._prompt("", assistant=True), "Style. open, Claude Code.")

    def test_only_the_gpu_is_warmed_up_with_a_whole_pass(self) -> None:
        for device, passes in (("cpu", 0), ("cuda", 1)):
            transcriber = object.__new__(whisper_worker.Transcriber)
            transcriber.arguments, transcriber.language = SimpleNamespace(device=device), "en"
            transcriber.model = mock.Mock()
            transcriber.model.transcribe.return_value = ([], None)
            with self.subTest(device), mock.patch.object(whisper_worker, "speech_only"):
                transcriber._warm_up()
                self.assertEqual(transcriber.model.transcribe.call_count, passes)


if __name__ == "__main__":
    unittest.main()
