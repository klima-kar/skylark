import io
import json
import sys
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from skylark import paths
from skylark.assistant import t3
from skylark.config import Config, Problem
from skylark.input import layout, solaar
from skylark.setup import (
    assistant_checks,
    desktop_checks,
    doctor,
    downloads,
    installer,
    links,
    packages,
    speech_checks,
    system,
)
from skylark.setup.check import Check
from skylark.speech import gpu
from skylark.speech.models import MODELS
from tests.temporary import InTemporaryFolder

CLAUDE = {
    "id": "claudeAgent",
    "label": "Claude",
    "ready": True,
    "hooks": True,
    "models": [{"id": "sonnet", "label": "Sonnet", "options": [], "default": True}],
}
CODEX = {**CLAUDE, "id": "codex", "label": "Codex", "hooks": False}


def states(checks) -> list[tuple[str, str]]:
    return [(check.title, check.state) for check in checks]


class Links(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.icon = self.folder / "icons/skylark.svg"
        self.replace(links, "LINKS", (links.Link(self.icon, paths.LOGO),))
        self.output_of = mock.Mock(return_value="")
        self.replace(links, "output_of", self.output_of)

    def test_running_programs_are_told_about_the_new_icon(self) -> None:
        def icon_is_there(*command: str) -> str:
            self.assertTrue(self.icon.exists())
            return ""

        self.output_of.side_effect = icon_is_there
        with redirect_stdout(io.StringIO()):
            links.create()
        self.assertIn("iconChanged", self.output_of.call_args.args)

    def test_only_its_own_links_are_removed(self) -> None:
        with redirect_stdout(io.StringIO()):
            links.create()
            links.remove()
            self.assertFalse(self.icon.is_symlink())
            self.icon.write_text("someone else's")
            links.remove()
        self.assertTrue(self.icon.exists())


class Doctor(InTemporaryFolder):
    def run_with(self, *checks) -> list[Check]:
        self.replace(doctor, "_CHECKS", checks)
        return doctor.run(Config())

    def test_one_broken_check_does_not_hide_the_others(self) -> None:
        def broken(_config):
            yield Check("core", "First", "ok")
            raise KeyError("x")

        found = self.run_with(broken, lambda _config: iter([Check("core", "Second", "ok")]))
        self.assertEqual(states(found), [("First", "ok"), ("A check failed", "warn"), ("Second", "ok")])

    def test_settings_that_cannot_be_read_are_a_failure_and_unknown_ones_a_warning(self) -> None:
        self.replace(doctor, "_CHECKS", ())
        for readable, state in ((False, "fail"), (True, "warn")):
            problem = Problem("line 1", readable)
            with mock.patch.object(doctor.settings, "load", return_value=(Config(), problem)):
                self.assertEqual(states(doctor.run()), [("Settings file", state)])

    def test_report(self) -> None:
        checks = [Check("core", "One", "ok", "fine"), Check("gpu", "Two", "fail", "bad", "repair")]
        self.replace(doctor, "run", lambda: checks)
        with redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(doctor.report(as_json=False), 1)
        self.assertEqual(printed.getvalue(), "✓ One: fine\n✗ Two: bad\n    → repair\n")
        with redirect_stdout(io.StringIO()) as printed:
            doctor.report(as_json=True)
        self.assertEqual(json.loads(printed.getvalue())[1]["fix"], "repair")


class Desktop(InTemporaryFolder):
    def test_a_layout_without_the_letters_of_the_language(self) -> None:
        self.replace(layout, "current", lambda: ("us", ""))
        self.replace(layout, "keys", lambda *_layout: dict.fromkeys("abc"))
        _, keyboard = desktop_checks.typing(Config(language="de"))
        self.assertEqual(keyboard.state, "warn")
        self.assertIn("has no ä ö ü ß:", keyboard.detail)
        _, keyboard = desktop_checks.typing(Config(language="en"))
        self.assertEqual((keyboard.state, keyboard.detail), ("ok", "us"))

    def test_how_to_start_talking(self) -> None:
        self.replace(solaar, "button", lambda: "")
        self.assertEqual([check.state for check in desktop_checks.triggers(Config())], ["fail"])
        self.replace(solaar, "button", lambda: "Back Button")
        self.replace(solaar, "running", lambda: False)
        config = Config(shortcut_new="F9", shortcut_continue="F10")
        start, mouse = desktop_checks.triggers(config)
        self.assertEqual((start.state, start.detail), ("ok", "Back Button (Solaar) · F9 · F10"))
        self.assertEqual(mouse.state, "warn")

    def test_a_shortcut_kde_refused(self) -> None:
        status = {"headline": "Ready", "shortcut_errors": {"new": "taken"}}
        self.replace(desktop_checks, "send", lambda _message: status)
        running, shortcut = desktop_checks.service(Config())
        self.assertEqual((running.state, running.detail), ("ok", "Ready"))
        self.assertEqual((shortcut.state, shortcut.detail), ("fail", "taken"))
        self.replace(desktop_checks, "send", lambda _message: None)
        self.assertEqual([check.state for check in desktop_checks.service(Config())], ["fail"])

    def test_missing_packages(self) -> None:
        self.replace(packages, "output_of", lambda *command: None if command[-1] == "libnotify" else "")
        self.replace(packages.shutil, "which", lambda _name: None)
        self.assertEqual(packages.missing(), ["libnotify", "uv"])


class Speech(InTemporaryFolder):
    def test_a_card_that_is_not_set_up(self) -> None:
        self.replace(gpu, "runtime", lambda _wanted: "docker")
        self.replace(gpu, "image_exists", lambda _image: False)
        self.replace(gpu, "docker_answers", lambda: True)
        self.replace(gpu, "vram_gb", lambda: gpu.Memory(1, 16))
        config = Config(cpu_python=sys.executable, models_dir=str(self.folder))
        python, model, card = speech_checks.whisper(config)
        self.assertEqual((python.state, model.state, card.state), ("ok", "fail", "warn"))
        self.assertIn("There is a card (16 GB VRAM), but it lacks the image", card.detail)
        self.replace(gpu, "docker_answers", lambda: False)
        self.assertIn("it lacks access to Docker", list(speech_checks.whisper(config))[-1].detail)
        self.replace(gpu, "image_exists", lambda _image: True)
        self.assertEqual(len(list(speech_checks.whisper(config))), 5)
        config.mode = "cpu"
        self.assertEqual(len(list(speech_checks.whisper(config))), 2)

    def test_the_voice(self) -> None:
        voice = self.folder / "pl_PL-gosia-medium.onnx"
        config = Config(tts_python=sys.executable, tts_voice=str(voice))
        (missing,) = speech_checks.voice(config)
        self.assertEqual((missing.state, missing.fix), ("warn", "skylark fetch voice pl_PL-gosia-medium"))
        voice.touch()
        self.assertEqual([check.state for check in speech_checks.voice(config)], ["ok"])


class Installation(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        self.commands: list[tuple[str, ...]] = []
        self.answers = False
        self.replace(gpu, "docker_answers", lambda: self.answers)
        self.replace(gpu, "image_exists", lambda _image: False)
        self.replace(installer, "_run", lambda *command: self.commands.append(command))
        self.replace(system, "_as_root", lambda *command: self.commands.append(command))
        self.replace(system, "_install_packages", lambda: None)
        self.replace(system, "_allow_typing_and_clicking", lambda: None)
        self.replace(system, "_AMD_COMPUTE", self.folder)

    def output(self, step: Callable[[], None]) -> str:
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(output):
            step()
        return output.getvalue()

    def test_the_image_waits_for_access_to_docker(self) -> None:
        settings = Config(gpu_runtime="docker")
        self.assertIn("log in again", self.output(lambda: installer._install_gpu_support(settings)))
        self.assertEqual(self.commands, [])
        self.answers = True
        self.output(lambda: installer._install_gpu_support(settings))
        self.assertEqual(self.commands[0][:2], ("docker", "build"))

    def test_only_an_installed_docker_is_enabled(self) -> None:
        self.replace(system.shutil, "which", lambda _name: None)
        self.output(system.prepare)
        self.assertEqual(self.commands, [])
        self.replace(system.shutil, "which", lambda name: name)
        self.output(system.prepare)
        self.assertIn("usermod -aG docker", self.commands[0][2])


class Assistant(InTemporaryFolder):
    def setUp(self) -> None:
        super().setUp()
        (self.folder / "CLAUDE.md").touch()
        self.claude_settings = self.folder / "claude.json"
        self.t3_settings = self.folder / "userdata/settings.json"
        self.t3_settings.parent.mkdir()
        self.replace(assistant_checks, "_CLAUDE_CODE_SETTINGS", self.claude_settings)
        self.replace(assistant_checks, "output_of", lambda *_command, **_options: "[]")
        self.replace(t3, "home", lambda: self.folder)
        self.replace(t3, "cli", lambda _config: "t3")
        self.replace(t3, "providers", lambda: [CLAUDE, CODEX])

    def checked(self, provider: str, model: str = "sonnet") -> list[str]:
        config = Config(
            assistant_project=str(self.folder), assistant_provider=provider, assistant_model=model
        )
        return [check.state for check in assistant_checks.assistant(config)]

    def test_claude_has_the_tools_from_claude_code(self) -> None:
        self.assertEqual(self.checked("claudeAgent"), ["ok", "ok", "fail"])
        server = {"command": str(paths.LAUNCHER), "args": ["mcp"]}
        projects = {"/other": {}, "/repo": {"mcpServers": {"skylark": server}}}
        self.claude_settings.write_text(json.dumps({"projects": projects}))
        self.assertEqual(self.checked("claudeAgent"), ["ok", "ok", "ok"])

    def test_others_have_the_tools_from_t3_code(self) -> None:
        self.assertEqual(self.checked("codex"), ["ok", "ok", "warn", "warn"])
        self.t3_settings.write_text(json.dumps({"title": "skylark", "other": {"args": ["mcp"]}}))
        self.assertEqual(self.checked("codex"), ["ok", "ok", "warn", "warn"])
        servers = {"skylark": {"command": str(paths.LAUNCHER), "args": ["mcp"]}}
        self.t3_settings.write_text(json.dumps({"projects": {"id": {"mcpServers": servers}}}))
        self.assertEqual(self.checked("codex"), ["ok", "ok", "ok", "warn"])

    def test_a_provider_or_model_that_is_not_there(self) -> None:
        self.assertEqual(self.checked("cursor"), ["ok", "fail"])
        self.assertEqual(self.checked("codex", "gone")[1], "fail")

    def test_without_t3_code(self) -> None:
        self.replace(t3, "cli", lambda _config: None)
        self.assertEqual(self.checked("claudeAgent"), ["warn"])


class Downloads(InTemporaryFolder):
    def test_a_voice_is_installed_once_its_model_is_there(self) -> None:
        opened = []

        def answer(address: str, timeout: float) -> io.BytesIO:
            opened.append(address.rsplit("/", 1)[1])
            return io.BytesIO(b"sound")

        self.replace(downloads, "VOICES_DIR", self.folder)
        self.replace(downloads.urllib.request, "urlopen", answer)
        path = downloads.voice("en_GB-alba-medium")
        self.assertEqual(path.read_bytes(), b"sound")
        self.assertEqual(opened, ["en_GB-alba-medium.onnx.json", "en_GB-alba-medium.onnx"])
        downloads.voice("en_GB-alba-medium")
        self.assertEqual((len(opened), len(list(self.folder.iterdir()))), (2, 2))

    def test_a_model_is_downloaded_by_whispers_own_python(self) -> None:
        python = self.folder / "python"
        python.write_text(
            '#!/bin/sh\nmkdir -p "$5/$FOLDER/snapshots/1" && touch "$5/$FOLDER/snapshots/1/model.bin"\n'
        )
        python.chmod(0o755)
        config = Config(cpu_python=str(python), models_dir=str(self.folder / "models"))
        with mock.patch.dict("os.environ", {"FOLDER": MODELS["large-v2"].cache_folder}):
            self.assertEqual(downloads.whisper(config, "large-v2").name, "1")
        python.write_text("#!/bin/sh\necho 'first\nno network' >&2; exit 1\n")
        with self.assertRaisesRegex(OSError, "^no network$"):
            downloads.whisper(config, "large-v3")

    def test_unknown_names(self) -> None:
        for fetch in (lambda: downloads.voice("x"), lambda: downloads.whisper(Config(), "x")):
            self.assertRaisesRegex(ValueError, "unknown", fetch)


if __name__ == "__main__":
    unittest.main()
