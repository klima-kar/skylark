"""python3 -m unittest discover -s tests"""

import json
import os
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
from skylark import paths
from skylark import config  # noqa: E402
from skylark.speech import gpu  # noqa: E402
from skylark import i18n  # noqa: E402
from skylark.input import shortcuts  # noqa: E402
from skylark.assistant import t3  # noqa: E402
from skylark.assistant import turns  # noqa: E402

FILE = """# top
language = "pl"  # spoken
vocabulary = [
  "a [b]",
  "c",
]
# about speed
tts_speed = 2.0

# My pages.
[places]
# kept
"Home" = "https://home.example/"

[other]
x = 1
"""


class Write(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.real = Path(tmp.name) / "real.toml"
        self.real.write_text(FILE)
        link = Path(tmp.name) / "config.toml"
        link.symlink_to(self.real)
        for name, value in (("CONFIG_FILE", link), ("CONFIG_DIR", Path(tmp.name))):
            p = mock.patch.object(config, name, value)
            p.start()
            self.addCleanup(p.stop)

    def data(self):
        return tomllib.loads(self.real.read_text())

    def test_changes_one_value_and_keeps_the_rest(self):
        before = self.data()
        config.write("tts_speed", 1.25)
        self.assertEqual(self.data(), before | {"tts_speed": 1.25})
        for comment in ("# top", "# about speed", "# My pages.", "# kept"):
            self.assertIn(comment, self.real.read_text())
        self.assertTrue(paths.CONFIG_FILE.is_symlink())

    def test_replaces_a_list_over_several_lines(self):
        config.write("vocabulary", ['z "q"', "ż]"])
        self.assertEqual(self.data()["vocabulary"], ['z "q"', "ż]"])
        self.assertEqual(self.data()["tts_speed"], 2.0)

    def test_a_new_setting_goes_above_the_tables(self):
        config.write("hud", False)
        self.assertIs(self.data()["hud"], False)
        self.assertLess(self.real.read_text().index("hud"), self.real.read_text().index("# My pages."))

    def test_table(self):
        config.write_table("places", {"Poczta": "https://p.example/", 'a "b"': "https://q.example/"})
        self.assertEqual(self.data()["places"], {"Poczta": "https://p.example/", 'a "b"': "https://q.example/"})
        self.assertEqual(self.data()["other"], {"x": 1})
        self.assertIn("# kept", self.real.read_text())
        config.write_table("places", {})
        self.assertEqual(self.data()["places"], {})

    def test_the_example_takes_every_setting(self):
        self.real.write_text(config.EXAMPLE.read_text())
        default = config.Config()
        for key in config.Config.__dataclass_fields__:
            if key != "places":
                config.write(key, getattr(default, key))
        config.write_table("places", {"x": "y"})
        cfg, err = config.load()
        self.assertIsNone(err)
        self.assertEqual(cfg, config.Config(places={"x": "y"}))


class Providers(unittest.TestCase):
    def test_reads_t3s_lists(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"T3CODE_HOME": tmp}):
            caches = Path(tmp) / "caches"
            caches.mkdir()
            model = {"slug": "m1", "name": "Model 1", "isDefault": True, "capabilities": {"optionDescriptors": [
                {"id": "effort", "label": "Effort", "type": "select", "options": [{"id": "low"}, {"id": "high", "isDefault": True}]},
                {"id": "fast", "type": "boolean", "currentValue": False}]}}
            for name, d in {"a": {"enabled": True, "instanceId": "codex", "driver": "codex", "status": "ready", "models": [model]},
                            "b": {"enabled": True, "instanceId": "claudeAgent", "driver": "claudeAgent", "status": "error", "models": [model]},
                            "off": {"enabled": False, "instanceId": "x", "models": [model]}, "odd": [1]}.items():
                (caches / f"{name}.json").write_text(json.dumps(d))
            (caches / "broken.json").write_text("{")
            claude, codex = t3.providers()
        self.assertEqual((claude["id"], claude["hooks"], claude["ready"]), ("claudeAgent", True, False))
        self.assertEqual((codex["id"], codex["hooks"], codex["ready"]), ("codex", False, True))
        self.assertEqual([(o["id"], o["default"]) for o in codex["models"][0]["options"]], [("effort", "high"), ("fast", "false")])


class Keys(unittest.TestCase):
    def test_key_code(self):
        self.assertEqual(shortcuts.key_code("Meta+Alt+Space"), 0x10000000 | 0x08000000 | 0x20)
        self.assertEqual(shortcuts.key_code("Ctrl+F9"), 0x04000000 | 0x01000038)
        for text in ("", "nonsense", "Ctrl+K, Ctrl+B"):
            self.assertEqual(shortcuts.key_code(text), 0, text)


class Nvidia(unittest.TestCase):
    def test_memory_from_nvidia_smi(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "nvidia-smi"
            fake.write_text("#!/bin/sh\necho '2048, 12288'\n")
            fake.chmod(0o755)
            real = Path.exists
            with mock.patch.dict(os.environ, {"PATH": f"{tmp}:{os.environ['PATH']}"}), \
                    mock.patch.object(Path, "exists", lambda p: False if str(p) == "/dev/kfd" else real(p)):
                self.assertEqual(gpu.vram_gb(), (2.0, 12.0))
                self.assertEqual(gpu.runtime(), "venv")

    def test_libraries_in_the_venv(self):
        with tempfile.TemporaryDirectory() as tmp:
            python = Path(tmp) / "bin/python"
            self.assertIsNone(gpu.cuda_env(python))
            for lib in ("cublas", "cudnn"):
                (Path(tmp) / f"lib/python3.12/site-packages/nvidia/{lib}/lib").mkdir(parents=True)
            self.assertIn("nvidia/cublas/lib", gpu.cuda_env(python)["LD_LIBRARY_PATH"])


class WithoutHooks(unittest.TestCase):
    """An agent that reports nothing (Codex) hears the user through its desktop tools."""

    def test_stop_and_correction(self):
        i18n.use("en")
        steps = []
        ts = turns.Turns(on_step=lambda _t, step: steps.append(step))
        self.assertIsNone(ts.tool("open_url", {"url": "https://a.example"}))
        turn = ts.start("otwórz", "otwórz")
        self.assertIsNone(ts.tool("open_url", {"url": "https://a.example"}))
        self.assertEqual(steps, ["Opening a page: a.example"])
        ts.correct("nie to")
        self.assertIn("nie to", ts.tool("open_url", {}))
        self.assertIsNone(ts.tool("open_url", {}))
        ts.halt()
        self.assertIn("stop", ts.tool("open_url", {}))
        self.assertEqual(ts.finish(turn), [])

    def test_a_turn_with_hooks_is_left_to_them(self):
        ts = turns.Turns()
        ts.start("otwórz", "otwórz")
        ts.hook({"event": "UserPromptSubmit", "session": "s", "prompt": "otwórz"})
        ts.correct("nie to")
        self.assertIsNone(ts.tool("open_url", {}))


if __name__ == "__main__":
    unittest.main()
