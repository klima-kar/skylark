import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))

from evdev import ecodes
from PyQt6.QtDBus import QDBusMessage

from skylark.input import layout, modifiers, shortcuts, solaar, typer
from skylark.input.modifiers import DoubleEsc, Keyboards
from skylark.input.shortcuts import Shortcuts, key_code
from skylark.input.typer import Typer, to_typeable
from tests.temporary import InTemporaryFolder

LISTED_BY_SOLAAR = """solaar version 1.1.20

Bolt Receiver
  Device path  : /dev/hidraw16
  Has 2 paired device(s) out of a maximum of 6.

  1: MX Keys
     Codename     : MX Keys
     Kind         : keyboard
     Has 1 reprogrammable keys:
         0: Host Switch Channel 1     , default: Host Switch Channel 1       => Host Switch Channel 1
             nonstandard, divertable, persistently_divertable, pos:0, group:0

  2: MX Master 3S
     Codename     : MX Master 3S
     Kind         : mouse
     Has 3 reprogrammable keys:
         0: Left Button               , default: Left Click                  => Left Click
             analytics_key_events, reprogrammable, mse, pos:0, group:1, group mask:g1
             reporting: default
         1: Smart Shift               , default: Smart Shift                 => Smart Shift
             analytics_key_events, persistently_divertable, divertable, reprogrammable, mse, pos:0, group:2
             reporting: default
         2: Virtual Gesture Button    , default: Virtual Gesture Button      => Virtual Gesture Button
             force_raw_xy, raw_xy, virtual, divertable, pos:0, group:3, group mask:empty
             reporting: default

MX Vertical Wireless Mouse
     Codename     : MX Vertical
     Kind         : mouse
     Has 1 reprogrammable keys:
         5: DPI Switch                , default: Dpi Switch                  => Dpi Switch
             analytics_key_events, raw_xy, persistently_divertable, divertable, reprogrammable, mse, pos:0
             reporting: ['diverted']
"""
RULES_OF_THE_USER = """%YAML 1.3
---
- Key: [Back Button, pressed]
- Execute: [playerctl, play-pause]
...
"""


class SolaarButton(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        (self.folder / "show.txt").write_text(LISTED_BY_SOLAAR)
        listing, calls = f"{self.folder}/show.txt", f"{self.folder}/calls"
        self.program("solaar", f'if [ "$1" = show ]; then cat "{listing}"; else echo "$*" >> "{calls}"; fi')
        self.program("systemctl", "exit 0")
        self.rules = self.folder / "config/solaar/rules.yaml"
        self.replace(solaar, "RULES", self.rules)
        self.search_programs_in(f"{self.folder}:/usr/bin:/bin")

    def program(self, name: str, body: str) -> None:
        path = self.folder / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def search_programs_in(self, path: str) -> None:
        patch = mock.patch.dict(os.environ, PATH=path)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_buttons_it_can_have(self):
        self.assertEqual(solaar.buttons(), [("MX Master 3S", "Smart Shift"), ("MX Vertical", "DPI Switch")])

    def test_connecting_twice_and_disconnecting_keep_the_rules_of_the_user(self):
        self.rules.parent.mkdir(parents=True)
        self.rules.write_text(RULES_OF_THE_USER)
        solaar.connect("MX Vertical", "DPI Switch")
        self.assertEqual(self.rules.with_name("rules.yaml.bak").read_text(), RULES_OF_THE_USER)
        solaar.connect("MX Master 3S", "Smart Shift")
        self.assertEqual(solaar.button(), "Smart Shift")
        rules = self.rules.read_text()
        for part, times in (
            ('skylark" press', 1),
            ('skylark" release', 1),
            ("playerctl", 1),
            ("DPI Switch", 0),
        ):
            self.assertEqual(rules.count(part), times, part)
        solaar.disconnect()
        self.assertEqual((solaar.button(), self.rules.read_text()), ("", RULES_OF_THE_USER))
        last_call = (self.folder / "calls").read_text().splitlines()[-1]
        self.assertEqual(last_call, "config MX Master 3S divert-keys Smart Shift Regular")

    def test_the_rules_are_yaml_solaar_can_read(self):
        try:
            import yaml
        except ImportError:
            self.skipTest("no yaml")
        solaar.connect("MX Vertical", "DPI Switch")
        pressed, released = yaml.safe_load_all(self.rules.read_text().removeprefix("%YAML 1.3\n"))
        self.assertEqual(pressed[0]["Key"], ["DPI Switch", "pressed"])
        self.assertEqual(released[0]["Key"], ["DPI Switch", "released"])
        self.assertEqual(pressed[1]["Execute"], ["sh", "-c", 'exec "$HOME/.local/bin/skylark" press'])

    def test_a_name_that_would_break_the_rules(self):
        self.assertRaises(ValueError, solaar.connect, "MX Vertical", "x, pressed]\n- Execute: [rm")
        self.assertFalse(self.rules.exists())

    def test_nothing_without_solaar(self):
        (self.folder / "solaar").unlink()
        self.search_programs_in(str(self.folder))
        self.assertEqual((solaar.installed(), solaar.button()), (False, ""))
        solaar.disconnect()
        self.assertFalse(self.rules.exists())


class Layouts(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.kde: dict[str, object] = {}
        self.replace(layout, "_ask_kde", lambda method, _kind, otherwise: self.kde.get(method, otherwise))
        folders = {"XDG_CONFIG_HOME": str(self.folder), "XDG_CONFIG_DIRS": str(self.folder / "shared")}
        environment = mock.patch.dict(os.environ, folders)
        environment.start()
        self.addCleanup(environment.stop)
        layout._ask_kreadconfig.cache_clear()
        self.addCleanup(layout._ask_kreadconfig.cache_clear)

    def answers(self, *outputs: tuple[str, str]) -> None:
        def run(command: list[str], **_options: object) -> SimpleNamespace:
            said = next((output for part, output in outputs if part in " ".join(command)), None)
            if said is None:
                raise subprocess.TimeoutExpired(command, 2)
            return SimpleNamespace(stdout=said)

        self.replace(subprocess, "run", run)

    def test_the_layout_decides_what_can_be_typed(self):
        if not layout.keys("us"):
            self.skipTest("no libxkbcommon")
        text = "Zażółć „gęślą” jaźń…"
        self.assertEqual(to_typeable(text, layout.keys("pl")), 'Zażółć "gęślą" jaźń...')
        self.assertEqual(to_typeable(text, layout.keys("us")), 'Zazolc "gesla" jazn...')
        self.assertEqual(to_typeable("straße 日", layout.keys("us")), "strasse ")
        self.assertNotEqual(layout.keys("de")["z"], layout.keys("us")["z"])

    def test_the_layout_in_use_in_kde(self):
        self.kde = {"getLayoutsList": [("us", "", "English"), ("pl", "", "Polish")], "getLayout": 1}
        self.answers(("kreadconfig6", ",dvorak\n"))
        self.assertEqual(layout.current(), ("pl", "dvorak"))
        self.kde["getLayout"] = 0
        self.assertEqual(layout.current(), ("us", ""))

    def test_the_variants_are_read_again_after_a_change(self):
        self.kde = {"getLayoutsList": [("pl", "", "Polish")]}
        self.answers()
        self.assertEqual(layout.current(), ("pl", ""))
        self.answers(("kreadconfig6", "phonetic"))
        self.assertEqual(layout.current(), ("pl", "phonetic"))
        for folder, variant in (("shared", "legacy"), (".", "dvorak"), (".", "nodeadkeys")):
            written = self.folder / folder / "kxkbrc"
            written.parent.mkdir(exist_ok=True)
            written.write_text(variant)
            self.answers(("kreadconfig6", variant))
            self.assertEqual(layout.current(), ("pl", variant))

    def test_a_relative_folder_of_settings_is_ignored_as_kde_does(self):
        self.kde = {"getLayoutsList": [("pl", "", "Polish")]}
        written = self.folder / ".config/kxkbrc"
        written.parent.mkdir()
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative", "HOME": str(self.folder)}):
            for variant in ("dvorak", "legacy"):
                written.write_text(variant)
                self.answers(("kreadconfig6", variant))
                self.assertEqual(layout.current(), ("pl", variant))

    def test_the_layout_of_the_system_without_kde(self):
        self.answers(("localectl", "  X11 Layout: de,us\n  X11 Variant: nodeadkeys,\n"))
        self.assertEqual(layout.current(), ("de", "nodeadkeys"))

    def test_nobody_knows_the_layout(self):
        self.answers()
        self.assertEqual(layout.current(), ("us", ""))


@unittest.skipUnless(shutil.which("dbus-daemon"), "no dbus-daemon")
class LayoutsOverDBus(InTemporaryFolder):
    def start(self, *command: str) -> str:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, text=True, env=self.environment)
        self.addCleanup(process.wait)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.kill)
        return process.stdout.readline().strip()

    def setUp(self):
        super().setUp()
        self.environment = {
            **os.environ,
            "XDG_CONFIG_HOME": str(self.folder),
            "XDG_CONFIG_DIRS": str(self.folder / "shared"),
        }
        self.environment["DBUS_SESSION_BUS_ADDRESS"] = self.start(
            "dbus-daemon", "--session", "--nofork", "--print-address"
        )

    def test_asked_from_a_thread_of_a_program_without_qt_application(self):
        keyboard = (sys.executable, "-m", "tests.fake_keyboard", '["us", "pl"]', "1")
        self.assertEqual(self.start(*keyboard), "ready")
        self.assertEqual(self.asked("layout._from_kde()"), "('pl', '')")

    def test_an_error_is_no_answer(self):
        self.assertEqual(self.asked("layout._from_kde()"), "None")

    def asked(self, question: str) -> str:
        program = (
            "import threading; from skylark.input import layout; "
            f"thread = threading.Thread(target=lambda: print({question})); "
            "thread.start(); thread.join()"
        )
        return self.start(sys.executable, "-c", program)


class Typing(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.device = mock.Mock()
        self.replace(typer, "UInput", mock.Mock(return_value=self.device))
        keys = {"a": layout.xkb.Press(30, False, False), "Ą": layout.xkb.Press(30, True, True)}
        self.replace(layout, "now", lambda: keys)

    def test_modifiers_are_held_around_the_key(self):
        self.assertTrue(Typer().type("Ą"))
        written = [call.args[1:] for call in self.device.write.call_args_list]
        shift, altgr, key = ecodes.KEY_LEFTSHIFT, ecodes.KEY_RIGHTALT, 30
        self.assertEqual(written, [(shift, 1), (altgr, 1), (key, 1), (key, 0), (altgr, 0), (shift, 0)])

    def test_cancelling_stops_half_way(self):
        keyboard = Typer()
        self.device.syn.side_effect = keyboard.cancel
        self.assertFalse(keyboard.type("aaa"))
        self.assertEqual(self.device.write.call_count, 2)

    def test_no_access_to_the_device(self):
        self.replace(typer, "UInput", mock.Mock(side_effect=OSError("denied")))
        keyboard = Typer()
        self.assertRaisesRegex(OSError, "no access to /dev/uinput: denied", keyboard.type, "a")
        self.assertIn("denied", keyboard.error)


class HeldKeys(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.devices = {
            "/dev/input/event1": self.device("Keyboard", ecodes.KEY_LEFTCTRL),
            "/dev/input/event2": self.device("skylark-keyboard", ecodes.KEY_LEFTCTRL),
            "/dev/input/event3": self.device("Mouse", ecodes.BTN_LEFT),
        }
        self.replace(modifiers, "list_devices", lambda: list(self.devices))
        self.replace(modifiers, "InputDevice", self.devices.__getitem__)

    def device(self, name: str, *keys: int) -> mock.Mock:
        device = mock.Mock()
        device.name = name
        device.capabilities.return_value = {ecodes.EV_KEY: list(keys)}
        device.active_keys.return_value = [ecodes.KEY_RIGHTCTRL, ecodes.KEY_LEFTSHIFT, ecodes.KEY_A]
        return device

    def test_only_modifiers_of_real_keyboards(self):
        self.assertEqual(Keyboards().held(), {"ctrl", "shift"})
        self.devices["/dev/input/event2"].active_keys.assert_not_called()
        self.devices["/dev/input/event3"].close.assert_called_once()

    def test_a_held_modifier_is_lifted_for_everyone_else(self):
        keyboard = self.devices["/dev/input/event1"]
        self.assertTrue(Keyboards().lift())
        steps = [
            (name, *arguments[1:]) for name, arguments, _ in keyboard.method_calls if name != "active_keys"
        ]
        ctrl, shift, end = ecodes.KEY_RIGHTCTRL, ecodes.KEY_LEFTSHIFT, ecodes.SYN_REPORT
        up = [("write", ctrl, 0), ("write", shift, 0), ("write", end, 0)]
        down = [("write", ctrl, 1), ("write", shift, 1), ("write", end, 0)]
        self.assertEqual(steps[1:], [*up, ("grab",), *down, ("ungrab",)])

    def test_a_keyboard_that_takes_no_events(self):
        self.devices["/dev/input/event1"].write.side_effect = OSError("read only")
        with self.assertLogs("skylark.keys", "WARNING"):
            self.assertFalse(Keyboards().lift())

    def test_an_unplugged_keyboard_is_looked_for_again(self):
        keyboards = Keyboards()
        self.assertTrue(keyboards.readable())
        old = self.devices["/dev/input/event1"]
        old.active_keys.side_effect = OSError
        self.assertEqual(keyboards.held(), set())
        self.devices["/dev/input/event1"] = self.device("Keyboard", ecodes.KEY_LEFTCTRL)
        self.assertEqual(keyboards.held(), {"ctrl", "shift"})
        old.close.assert_called_once()

    def test_no_keyboard_is_reported_once(self):
        self.devices.clear()
        keyboards = Keyboards()
        with self.assertLogs("skylark.keys") as logs:
            self.assertFalse(keyboards.readable() or keyboards.readable())
        self.assertEqual(len(logs.output), 1)


class DoublePress(unittest.TestCase):
    def fired_at(self, *presses: tuple[int, float]) -> list[float]:
        escape = DoubleEsc(0.6)
        return [moment for key, moment in presses if escape.completed_by(key, moment)]

    def test_only_two_quick_presses_in_a_row(self):
        esc, other = ecodes.KEY_ESC, ecodes.KEY_A
        self.assertEqual(self.fired_at((esc, 0.0), (esc, 0.5), (esc, 0.9)), [0.5])
        self.assertEqual(self.fired_at((esc, 0.0), (esc, 0.7), (esc, 1.2)), [1.2])
        self.assertEqual(self.fired_at((esc, 0.0), (other, 0.1), (esc, 0.2)), [])


class GlobalShortcuts(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.taken: set[int] = set()
        self.calls: list[str] = []
        self.replace(shortcuts, "_call", self.call)
        self.replace(shortcuts, "QDBusConnection", mock.Mock())

    def call(self, method: str, *arguments: object) -> mock.Mock:
        self.calls.append(method)
        reply = mock.Mock()
        reply.arguments.return_value = [arguments[0] not in self.taken]
        reply.type.return_value = QDBusMessage.MessageType.ReplyMessage
        return reply

    def test_key_codes(self):
        self.assertEqual(key_code("Meta+Alt+Space"), 0x10000000 | 0x08000000 | 0x20)
        self.assertEqual(key_code("Ctrl+F9"), 0x04000000 | 0x01000038)
        for text in ("", "nonsense", "Ctrl+K, Ctrl+B"):
            self.assertEqual(key_code(text), 0, text)

    def test_every_problem_is_named(self):
        self.taken = {key_code("Ctrl+F9")}
        self.assertEqual(
            Shortcuts().apply({"dictate": "nonsense", "new": "Ctrl+F9", "continue": ""}),
            {"dictate": "“nonsense” is not a shortcut", "new": "Ctrl+F9 is taken by another program or KDE"},
        )
        self.assertEqual(
            Shortcuts().apply({"dictate": "Meta+D", "new": "Meta+D"}),
            {"new": "Meta+D already means “Dictate”"},
        )

    def test_an_unchanged_shortcut_stays_registered(self):
        registered = Shortcuts()
        registered.apply({"dictate": "Meta+D"})
        self.assertEqual(self.calls[:2], ["setInactive", "unRegister"])
        self.calls.clear()
        self.assertEqual(registered.apply({"dictate": "Meta+D"}), {})
        self.assertEqual(self.calls, [])

    def test_only_registered_actions_are_reported(self):
        registered, pressed = Shortcuts(), []
        registered.pressed.connect(pressed.append)
        registered.apply({"dictate": "Meta+D", "new": ""})
        for action in ("dictate", "new"):
            message = QDBusMessage.createSignal("/component/skylark", "org.kde", "globalShortcutPressed")
            message.setArguments(["skylark", action, 0])
            registered._on_pressed(message)
        self.assertEqual(pressed, ["dictate"])


if __name__ == "__main__":
    unittest.main()
