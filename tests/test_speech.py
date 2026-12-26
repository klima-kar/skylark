import os
import sys
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

from skylark import paths
from skylark.config import Config
from skylark.speech import (
    backend,
    container,
    games,
    gpu,
    launch,
    placement,
    recorder,
    sounds,
    whisper_worker,
)
from skylark.speech.launch import Device, Launch
from skylark.speech.phrases import PhraseDetector
from skylark.speech.worker import Worker, WorkerError
from tests.temporary import InTemporaryFolder, wait_until

FAKE_WHISPER = """
import json, sys
print("not json")
print(json.dumps({"event": "ready", "load_s": 0.1}), flush=True)
for line in sys.stdin:
    request = json.loads(line)
    if request.get("cmd") == "quit":
        break
    if request["audio"] == "crash":
        sys.exit(3)
    print(json.dumps({"id": request["id"], "text": request["audio"].upper()}), flush=True)
"""
BROKEN_WHISPER = "import sys; print('no memory left', file=sys.stderr); sys.exit(1)"
NEVER_READY_WHISPER = "input()"


def microphone(*parts: tuple[float, float]) -> str:
    return (
        "import sys, numpy as np; sys.stdout.buffer.write(b''.join("
        f"np.full(int(s * 16000), v, dtype='f4').tobytes() for s, v in {parts}))"
    )


class Phrases(unittest.TestCase):
    def hear(self, detector: PhraseDetector, loudness: float, seconds: float) -> None:
        for _ in range(round(seconds / 0.02)):
            detector.hear(loudness, 0.02)

    def test_a_pause_after_enough_speech_ends_a_phrase(self) -> None:
        detector = PhraseDetector(pause_seconds=0.3)
        self.hear(detector, 0.001, 0.5)
        self.assertFalse(detector.phrase_ended(0.5))
        self.hear(detector, 0.05, 1)
        self.assertFalse(detector.phrase_ended(1.5))
        self.hear(detector, 0.001, 0.32)
        self.assertTrue(detector.phrase_ended(1.8))
        detector.start_phrase()
        self.assertFalse(detector.phrase_ended(0.1))

    def test_a_lull_needs_less_silence_once_the_button_is_up(self) -> None:
        detector = PhraseDetector(pause_seconds=0.3)
        self.hear(detector, 0.001, 0.5)
        self.assertFalse(detector.in_lull)
        self.hear(detector, 0.05, 0.5)
        self.hear(detector, 0.001, 0.06)
        self.assertFalse(detector.in_lull)
        detector.about_to_end = True
        self.assertTrue(detector.in_lull)

    def test_a_long_phrase_ends_at_a_shorter_pause_and_then_without_one(self) -> None:
        detector = PhraseDetector(pause_seconds=0.7)
        self.hear(detector, 0.001, 1)
        self.hear(detector, 0.05, 1)
        self.assertFalse(detector.phrase_ended(28))
        self.assertTrue(detector.phrase_ended(29.1))
        self.hear(detector, 0.001, 0.3)
        self.assertFalse(detector.phrase_ended(24))
        self.assertTrue(detector.phrase_ended(25))

    def test_a_single_word_ends_after_a_longer_pause(self) -> None:
        detector = PhraseDetector(pause_seconds=0.3)
        self.hear(detector, 0.001, 0.5)
        self.hear(detector, 0.05, 0.3)
        self.hear(detector, 0.001, 0.5)
        self.assertFalse(detector.phrase_ended(1.3))
        self.hear(detector, 0.001, 0.5)
        self.assertTrue(detector.phrase_ended(1.8))

    def test_quieter_speech_over_noise_is_not_a_lull(self) -> None:
        detector = PhraseDetector(pause_seconds=0.3)
        self.hear(detector, 0.01, 1)
        self.hear(detector, 0.1, 1)
        self.hear(detector, 0.03, 0.4)
        self.assertFalse(detector.in_lull)
        self.hear(detector, 0.01, 0.2)
        self.assertTrue(detector.in_lull)


class Recording(InTemporaryFolder):
    def record(self, code: str, on_phrase=lambda _audio, _draft: False, **options) -> recorder.Recorder:
        self.replace(recorder, "_pipewire_command", lambda _source: [sys.executable, "-c", code])
        self.levels, self.limits = [], []
        options = {"max_seconds": 60, "pause_s": 0.3, **options}
        recording = recorder.Recorder(
            on_level=self.levels.append,
            on_limit=lambda: self.limits.append(True),
            on_phrase=on_phrase,
            **options,
        )
        recording.start()
        recording._reader.join()
        return recording

    def test_phrases_are_cut_in_the_middle_of_a_pause_and_nothing_is_lost(self) -> None:
        phrases = []
        sound = microphone((0.5, 0), (1, 0.1), (0.6, 0), (1, 0.1))
        recording = self.record(sound, lambda audio, _draft: phrases.append(audio) or True)
        rest = recording.stop()
        self.assertEqual(recording.phrases, 1)
        self.assertAlmostEqual(phrases[0].size / recorder.RATE, 1.65, delta=0.03)
        np.testing.assert_array_equal(np.concatenate([*phrases, rest]), recording.all_audio())
        self.assertGreater(max(self.levels), 0.8)

    def test_a_draft_is_asked_for_in_every_lull_and_lives_until_speech_returns(self) -> None:
        self.assertEqual(self.drafts_of((0.3, 0), (0.5, 0.1), (0.2, 0), (0.5, 0.1), (0.2, 0)), ([1, 2], 2))
        self.assertEqual(self.drafts_of((0.3, 0), (0.5, 0.1), (0.2, 0), (0.5, 0.1)), ([1], None))
        self.assertEqual(self.drafts_of((0.6, 0)), ([], None))

    def test_a_phrase_takes_its_draft(self) -> None:
        taken = []
        recording = self.record(
            microphone((0.3, 0), (1, 0.1), (0.4, 0)),
            lambda _audio, draft: taken.append(draft) or True,
            on_lull=lambda _audio: "draft",
        )
        self.assertEqual((taken, recording.draft), (["draft"], None))

    def drafts_of(self, *parts: tuple[float, float]) -> tuple[list[int], int | None]:
        drafts = []
        recording = self.record(
            microphone(*parts), on_lull=lambda _audio: drafts.append(len(drafts) + 1) or len(drafts)
        )
        return drafts, recording.draft

    def test_a_failure_is_told_once_nothing_was_recorded(self) -> None:
        recording = self.record("import sys; sys.exit('no microphone')")
        self.assertEqual((recording.error, recording.stop().size), ("no microphone", 0))

    def test_the_limit_is_reported_once(self) -> None:
        self.record("import sys; sys.stdout.buffer.write(bytes(12800))", max_seconds=0)
        self.assertEqual(self.limits, [True])

    def test_a_chosen_microphone(self) -> None:
        self.assertIn("mic.usb", recorder._pipewire_command("mic.usb"))
        self.assertNotIn("--target", recorder._pipewire_command(""))


class SoundFiles(InTemporaryFolder):
    def test_every_sound_is_written_once_per_volume(self) -> None:
        sounds.Sounds(self.folder, 0.25)
        with wave.open(str(self.folder / "assistant_continue-v2-25.wav")) as file:
            samples = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2")
        self.assertEqual(len(list(self.folder.iterdir())), 7)
        self.assertTrue(1000 < np.abs(samples).max() <= 0.125 * 32767)


class Graphics(InTemporaryFolder):
    def test_memory_from_nvidia_smi(self) -> None:
        fake = self.folder / "nvidia-smi"
        fake.write_text("#!/bin/sh\necho '2048, 12288'\n")
        fake.chmod(0o755)
        self.replace(gpu, "_ROCM_DEVICE", self.folder / "kfd")
        with mock.patch.dict(os.environ, {"PATH": f"{self.folder}:{os.environ['PATH']}"}):
            self.assertEqual(gpu.vram_gb(), (2.0, 12.0))
            self.assertEqual(gpu.runtime(), "venv")

    def test_libraries_in_the_venv(self) -> None:
        python = self.folder / "bin/python"
        self.assertIsNone(gpu.cuda_env(python))
        for library in ("cublas", "cudnn"):
            (self.folder / f"lib/python3.12/site-packages/nvidia/{library}/lib").mkdir(parents=True)
        self.assertIn("nvidia/cublas/lib", gpu.cuda_env(python)["LD_LIBRARY_PATH"])

    def test_a_lock_is_matched_by_inode_because_btrfs_shows_another_device(self) -> None:
        lock, table = self.folder / "lock", self.folder / "locks"
        lock.touch()
        self.replace(gpu, "_LOCK_TABLE", table)
        table.write_text(f"1: FLOCK  ADVISORY  WRITE 1 ff:ff:{lock.stat().st_ino} 0 EOF\n")
        self.assertTrue(gpu.lock_held(lock))
        table.write_text(f"1: POSIX  ADVISORY  WRITE 1 ff:ff:{lock.stat().st_ino} 0 EOF\n")
        self.assertFalse(gpu.lock_held(lock))
        self.assertFalse(gpu.lock_held(Path()))

    def test_obstacles(self) -> None:
        self.replace(gpu, "vram_gb", lambda: gpu.Memory(8, 16))
        self.replace(gpu, "rocm_pids", lambda: {os.getpid()})
        self.assertIn("python", gpu.obstacle(5, 1, Path(), set()))
        self.assertIsNone(gpu.obstacle(5, 1, Path(), {os.getpid()}))
        self.assertIn("8.0 of 16 GB", gpu.obstacle(7.5, 1, Path(), {os.getpid()}))


class Games(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.replace(games, "_PROCESSES", self.folder)

    def process(self, pid: int, name: str, *arguments: str) -> None:
        folder = self.folder / str(pid)
        folder.mkdir()
        (folder / "comm").write_text(f"{name}\n")
        (folder / "cmdline").write_bytes(b"".join(argument.encode() + b"\0" for argument in arguments))

    def test_steam_alone_is_not_a_game(self) -> None:
        self.process(10, "steam", "/steam/steamrt64/steam", "-silent")
        self.process(11, "reaper", "/opt/REAPER/reaper", "song.rpp")
        self.process(12, "python3", "python3", "SteamLaunch")
        (self.folder / "13").mkdir()
        self.assertFalse(games.steam_runs_a_game())

    def test_a_game_from_the_library_or_added_by_hand(self) -> None:
        self.process(20, "reaper", "/steam/steamrt64/reaper", "SteamLaunch", "AppId=7", "--", "/games/a")
        self.assertTrue(games.steam_runs_a_game())

    def test_an_unreadable_process_list_is_no_game(self) -> None:
        self.replace(games, "_PROCESSES", self.folder / "missing")
        self.assertFalse(games.steam_runs_a_game())


class Placement(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.config = Config(models_dir=str(self.folder), gpu_runtime="docker", idle_unload_minutes=0)
        self.replace(Config, "model_path", lambda config, name: Path(config.models_dir) / name)
        self.replace(gpu, "image_exists", lambda _image: True)
        self.replace(gpu, "rocm_pids", set)
        self.replace(gpu, "vram_gb", lambda: gpu.Memory(self.used, 16))
        self.replace(games, "steam_runs_a_game", lambda: self.playing)
        self.used, self.playing = 1, False

    def refusal(self) -> str:
        with self.assertRaises(placement.GpuUnavailableError) as refused:
            placement.model_for_gpu(self.config, set())
        return refused.exception.reason

    def test_the_best_model_that_fits(self) -> None:
        self.assertEqual(placement.model_for_gpu(self.config, set()), "large-v3")
        self.used = 11
        self.assertEqual(placement.model_for_gpu(self.config, set()), "large-v3-turbo")
        self.used = 14
        self.assertIn("too little free VRAM", self.refusal())
        self.config.mode = "gpu"
        self.assertEqual(placement.model_for_gpu(self.config, set()), "large-v3")

    def test_refusals(self) -> None:
        self.config.mode = "cpu"
        self.assertEqual(self.refusal(), "mode: CPU only")
        self.config.mode = "auto"
        self.replace(gpu, "image_exists", lambda _image: False)
        self.replace(gpu, "docker_answers", lambda: True)
        self.assertIn("skylark install --gpu", self.refusal())
        self.replace(gpu, "docker_answers", lambda: False)
        self.assertIn("no access to Docker", self.refusal())

    def test_leaving_the_gpu(self) -> None:
        self.assertIsNone(placement.reason_to_leave_gpu(self.config, set(), loaded=True))
        self.replace(gpu, "rocm_pids", lambda: {os.getpid()})
        self.assertIsNone(placement.reason_to_leave_gpu(self.config, {os.getpid()}, loaded=True))
        self.assertIsNone(placement.reason_to_leave_gpu(self.config, set(), loaded=False))
        self.assertIn("left the GPU to", placement.reason_to_leave_gpu(self.config, set(), loaded=True))
        self.used = 15.7
        self.assertIn("little VRAM", placement.reason_to_leave_gpu(self.config, set(), loaded=False))
        self.config.mode = "gpu"
        self.assertIsNone(placement.reason_to_leave_gpu(self.config, set(), loaded=True))

    def test_a_game_gets_the_gpu_however_much_vram_is_free(self) -> None:
        self.playing = True
        self.assertIn("a game", placement.reason_to_leave_gpu(self.config, set(), loaded=True))
        self.assertIn("a game", placement.reason_to_leave_gpu(self.config, set(), loaded=False))
        self.assertIn("a game", self.refusal())
        self.config.mode = "gpu"
        self.assertIsNone(placement.reason_to_leave_gpu(self.config, set(), loaded=True))
        self.assertEqual(placement.model_for_gpu(self.config, set()), "large-v3")


class Launching(InTemporaryFolder):
    def test_the_worker_understands_its_command(self) -> None:
        self.replace(Config, "model_path", lambda _config, _name: self.folder)
        config = Config(cpu_python=sys.executable, language="pl", hotwords=["a b"], vocabulary=["Atlas"])
        command = launch.on_cpu(config).command
        with mock.patch.object(sys, "argv", command[2:]):
            arguments = whisper_worker.parse_arguments()
        self.assertEqual((arguments.device, arguments.language, arguments.threads), ("cpu", "pl", 8))
        self.assertEqual((arguments.hotwords, arguments.vocabulary), (["a b"], ["Atlas"]))
        self.assertIn("thanks for watching", arguments.hallucinations)

    def test_the_container_sees_the_models_folder_or_the_single_model(self) -> None:
        command = container.command("image", Path("/w.py"), Path("/models"), Path("/models/a/b"))
        self.assertEqual(command[-2:], ["--model", "/data/models/a/b"])
        self.assertIn("CT2_CUDA_ALLOCATOR=cub_caching", command)
        self.assertEqual(command[command.index("--user") + 1], f"{os.getuid()}:{os.getgid()}")
        command = container.command("image", Path("/w.py"), Path("/models"), Path("/own"))
        self.assertEqual(command[-2:], ["--model", "/data/model"])
        self.assertIn("/own:/data/model:ro", command)


class Workers(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.replace(paths, "STATE_DIR", self.folder)
        self.exits = threading.Event()

    def worker(self, code: str) -> Worker:
        how = Launch(Device.CPU, "small", [sys.executable, "-c", code])
        worker = Worker(how, lambda _worker: None, lambda _worker: self.exits.set())
        self.addCleanup(worker.stop)
        self.addCleanup(worker._process.stdout.close)
        return worker

    def test_answers_and_quits(self) -> None:
        worker = self.worker(FAKE_WHISPER)
        self.assertEqual(worker.transcribe("one", "", False)["text"], "ONE")
        self.assertEqual(worker.pid, worker._process.pid)
        worker.stop()
        self.assertEqual(worker._process.returncode, 0)

    def test_a_death_answers_whoever_waits(self) -> None:
        worker = self.worker(FAKE_WHISPER)
        with self.assertRaisesRegex(WorkerError, "has stopped"):
            worker.transcribe("crash", "", False)

    def test_the_last_line_of_the_log_says_why_it_did_not_start(self) -> None:
        worker = self.worker(BROKEN_WHISPER)
        self.assertTrue(self.exits.wait(5))
        self.assertEqual(worker.error, "no memory left")


class Backends(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.codes = {Device.GPU: FAKE_WHISPER, Device.CPU: FAKE_WHISPER}
        self.gpu_refusal, self.leave = "", None
        self.replace(paths, "STATE_DIR", self.folder)
        self.replace(backend, "IO_DIR", self.folder / "io")
        self.replace(backend, "_WATCH_INTERVAL_SECONDS", 0.05)
        self.replace(backend.shutil, "which", lambda _name: None)
        self.replace(placement, "model_for_gpu", self.model_for_gpu)
        self.replace(placement, "reason_to_leave_gpu", lambda *_arguments: self.leave)
        self.replace(launch, "on_gpu", lambda _config, _name: self.launched(Device.GPU))
        self.replace(launch, "on_cpu", lambda _config: self.launched(Device.CPU))
        self.notices = []
        self.config = Config()
        self.backend = backend.Backend(self.config, lambda: None, lambda *notice: self.notices.append(notice))
        self.addCleanup(self.backend.shutdown)

    def model_for_gpu(self, _config: Config, _own_pids: set[int]) -> str:
        if self.gpu_refusal:
            raise placement.GpuUnavailableError(self.gpu_refusal)
        return "large-v3"

    def launched(self, device: Device) -> Launch | None:
        code = self.codes[device]
        return Launch(device, device.value, [sys.executable, "-c", code]) if code else None

    def test_transcribes_on_the_gpu(self) -> None:
        reply = self.backend.transcribe("one")
        self.assertEqual((reply["text"], reply["backend"]), ("ONE", "gpu"))
        self.assertEqual(self.backend.status().active, "gpu")

    def test_the_cpu_serves_a_busy_gpu_and_leaves_once_the_gpu_is_free(self) -> None:
        self.gpu_refusal = "busy"
        self.assertEqual(self.backend.transcribe("one")["backend"], "cpu")
        self.gpu_refusal = ""
        self.backend.prepare()
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))
        self.assertTrue(wait_until(lambda: self.backend.status().cpu == "off"))
        self.assertEqual(self.backend.transcribe("two")["backend"], "gpu")

    def test_the_cpu_answers_while_the_gpu_loads(self) -> None:
        self.gpu_refusal = "busy"
        self.backend.transcribe("one")
        self.gpu_refusal, self.codes[Device.GPU] = "", NEVER_READY_WHISPER
        self.backend.prepare()
        self.assertEqual(self.backend.transcribe("two")["backend"], "cpu")
        self.assertEqual(self.backend.status().gpu, "loading")

    def test_a_gpu_that_cannot_load_hands_over_to_the_cpu(self) -> None:
        self.codes[Device.GPU] = BROKEN_WHISPER
        self.assertEqual(self.backend.transcribe("one")["backend"], "cpu")
        self.assertIn("GPU: no memory left", self.notices[0])

    def test_gives_up_at_once_when_nothing_can_start(self) -> None:
        self.gpu_refusal, self.codes[Device.CPU] = "busy", ""
        with self.assertRaisesRegex(WorkerError, "cannot start on the CPU"):
            self.backend.transcribe("one")

    def test_gives_up_after_three_tries(self) -> None:
        with self.assertRaisesRegex(WorkerError, "3 tries"):
            self.backend.transcribe("crash")

    def test_makes_room_for_another_gpu_job(self) -> None:
        self.backend.transcribe("one")
        self.leave = "left the GPU to: a game"
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "off"))
        self.assertEqual(self.backend.status().note, self.leave)
        self.assertTrue(wait_until(lambda: self.notices))

    def test_always_ready_unless_the_user_unloads_it(self) -> None:
        self.replace(backend, "_RETURN_INTERVAL_SECONDS", 0.05)
        self.backend.keep_ready()
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))
        self.backend.transcribe("one")
        self.leave = self.gpu_refusal = "a game"
        self.assertTrue(wait_until(lambda: self.backend.status().active == "cpu"))
        self.leave = self.gpu_refusal = ""
        self.assertTrue(wait_until(lambda: self.backend.status().active == "gpu"))
        self.backend.unload_all()
        self.assertFalse(wait_until(lambda: self.backend.status().gpu != "off", seconds=0.3))

    def test_right_after_the_computer_starts_nobody_is_told_of_a_model_they_did_not_use(self) -> None:
        started = time.monotonic()
        self.replace(backend, "_RETURN_INTERVAL_SECONDS", 0.05)
        self.replace(backend, "time", mock.Mock(monotonic=lambda: time.monotonic() - started + 60))
        self.backend.keep_ready()
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))
        self.leave = self.gpu_refusal = "a game"
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "off"))
        self.assertEqual(self.notices, [])

    def test_an_unused_model_that_left_the_gpu_sleeps_until_it_is_needed(self) -> None:
        self.replace(backend, "_RETURN_INTERVAL_SECONDS", 0.05)
        self.replace(backend, "_RETURN_INTERVAL_WHEN_UNUSED_SECONDS", 0.05)
        self.backend.keep_ready()
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))
        self.leave = self.gpu_refusal = "a game"
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "off"))
        self.assertFalse(wait_until(lambda: self.backend.status().cpu != "off", seconds=0.3))
        self.assertEqual(self.backend.transcribe("one")["backend"], "cpu")
        self.leave = self.gpu_refusal = ""
        self.assertTrue(wait_until(lambda: self.backend.status().active == "gpu"))

    def test_an_unused_model_does_not_hurry_back_to_the_gpu(self) -> None:
        self.replace(backend, "_RETURN_INTERVAL_SECONDS", 0.05)
        self.backend.keep_ready()
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))
        self.leave = "another job"
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "off"))
        self.leave = None
        self.assertFalse(wait_until(lambda: self.backend.status().gpu != "off", seconds=0.3))
        self.replace(backend, "_RETURN_INTERVAL_WHEN_UNUSED_SECONDS", 0.05)
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))

    def test_a_model_moved_to_the_cpu_by_the_user_does_not_sleep(self) -> None:
        self.replace(backend, "_RETURN_INTERVAL_SECONDS", 0.05)
        self.backend.keep_ready()
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "ready"))
        self.leave = self.gpu_refusal = "another job"
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "off"))
        self.config.mode = "cpu"
        self.assertTrue(wait_until(lambda: self.backend.status().active == "cpu"))

    def test_unloads_when_idle(self) -> None:
        self.config.idle_unload_minutes = 0.002
        self.backend.transcribe("one")
        self.assertTrue(wait_until(lambda: self.backend.status().gpu == "off"))
        self.assertIn("idle minutes", self.backend.status().note)


if __name__ == "__main__":
    unittest.main()
