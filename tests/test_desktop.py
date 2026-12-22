import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))

from evdev import ecodes

from skylark import paths
from skylark.config import Config
from skylark.desktop import accessibility, applications, keyboard, pointer, windows
from skylark.desktop.errors import DeskError
from skylark.desktop.pen import Pen
from skylark.desktop.screens import Bounds, Monitor, Spot, with_aliases
from skylark.desktop.window_control import WindowControl
from tests.fake_desktop import LEFT, RIGHT, control, screens, window
from tests.temporary import InTemporaryFolder


class Monitors(InTemporaryFolder):
    def aliases(self, *places: tuple[int, int]) -> dict[tuple[int, int], str]:
        monitors = [Monitor("", f"DP-{x}-{y}", x, y, 1920, 1080) for x, y in places]
        return {(monitor.x, monitor.y): alias for alias, monitor in with_aliases(monitors).items()}

    def test_names_by_position(self):
        self.assertEqual(self.aliases((0, 0)), {(0, 0): "main"})
        self.assertEqual(self.aliases((1920, 0), (0, 0)), {(0, 0): "left", (1920, 0): "right"})
        self.assertEqual(self.aliases((0, 1080), (0, 0)), {(0, 0): "top", (0, 1080): "bottom"})
        self.assertEqual(self.aliases((0, 0), (1920, 0), (3840, 0))[1920, 0], "middle")
        self.assertEqual(self.aliases((0, 0), (1, 0), (2, 0), (3, 0))[3, 0], "screen4")

    def test_pixels_of_the_screenshot_and_of_the_desktop(self):
        self.assertEqual((LEFT.scale, LEFT.image_size, RIGHT.scale), (0.5, (1568, 882), 1.0))
        self.assertEqual(LEFT.to_global(100, 50), (200, 100))
        self.assertEqual(LEFT.to_global(99999, -5), (3134, 0))
        self.assertEqual(screens().spot(3146, 20), Spot(RIGHT, 10, 20))
        self.assertIsNone(screens().spot(-1, 0))

    def test_the_monitor_meant(self):
        self.assertEqual(screens().monitor("DP-2"), RIGHT)
        self.assertEqual(screens((4000, 5)).monitor(None), RIGHT)
        self.assertEqual(screens(None).monitor(""), LEFT)
        with self.assertRaises(DeskError):
            screens().monitor("tv")

    def test_an_unknown_and_a_private_pointer(self):
        self.assertIn("unknown", screens(None).described_cursor()["note"])
        self.assertIn("private", screens((-5, 0)).described_cursor()["note"])
        self.assertEqual(screens((200, 100)).described_cursor(), {"monitor": "left", "x": 100, "y": 50})

    def test_drawings_land_on_the_desktop(self):
        overlay = mock.Mock()
        pen = Pen(screens(), lambda _names: overlay)
        pen.draw(
            [
                {"type": "circle", "monitor": "left", "x": 10, "y": 20, "r": 5},
                {"type": "svg", "monitor": "left"},
            ]
        )
        circle, drawing = overlay.show.call_args.args[0]
        self.assertEqual(circle, {"type": "circle", "x": 20, "y": 40, "r": 10, "screen": "DP-1"})
        self.assertEqual((drawing["w"], drawing["h"], drawing["view"]), (3136, 1764, [1568, 882]))

    def test_the_desktop_reaches_over_every_monitor(self):
        self.assertEqual(screens().desktop, Bounds(0, 0, 4704, 1764))


class PointerAndKeyboard(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.replace(time, "sleep", mock.Mock())
        self.sent = []
        self.device = SimpleNamespace(send=lambda *events: self.sent.extend(events))

    def point(self, action: str, *cursor: tuple[int, int], amount: int = 3) -> dict:
        hand = pointer.Pointer(screens(*cursor), mock.Mock(), self.device, threading.Lock())
        return hand.act(action, "left", 100, 50, amount)

    def test_a_jump_works_even_to_the_devices_last_position(self):
        self.assertTrue(self.point("move", (0, 0), (0, 0), (200, 100))["ok"])
        across = [value for _, axis, value in self.sent if axis == ecodes.ABS_X]
        self.assertEqual(across, [201, 200])

    def test_a_click_waits_until_the_mouse_is_still(self):
        self.point("double_click", (0, 0), (9, 9), (9, 9), (200, 100))
        presses = [value for kind, _, value in self.sent if kind == ecodes.EV_KEY]
        self.assertEqual(presses, [1, 0, 1, 0])

    def test_no_click_while_the_user_moves_the_mouse(self):
        with mock.patch.object(pointer, "SECONDS_TO_REACH_THE_TARGET", 0):
            self.assertFalse(self.point("click", (0, 0), (900, 900))["ok"])
        self.assertNotIn(ecodes.EV_KEY, [kind for kind, _, _ in self.sent])

    def test_scrolling_is_fine_nearby(self):
        self.point("scroll", (300, 180), amount=-2)
        self.assertEqual([value for _, code, value in self.sent if code == ecodes.REL_WHEEL], [1, 1])

    def test_shortcuts_follow_the_layout(self):
        german = {"z": (ecodes.KEY_Y, False, False), "/": (ecodes.KEY_7, True, False)}
        with mock.patch.object(keyboard.layout, "now", return_value=german):
            self.assertEqual(keyboard.key_codes("Ctrl + Z"), [ecodes.KEY_LEFTCTRL, ecodes.KEY_Y])
            self.assertEqual(keyboard.key_codes("shift+/"), [ecodes.KEY_LEFTSHIFT, ecodes.KEY_SLASH])
            self.assertEqual(keyboard.key_codes("+"), [ecodes.KEY_EQUAL])
            self.assertEqual(keyboard.key_codes("alt+F4"), [ecodes.KEY_LEFTALT, ecodes.KEY_F4])
            for unknown in ("ctrl+nope", "ż"):
                self.assertRaises(DeskError, keyboard.key_codes, unknown)


class WindowsAndApplications(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.replace(time, "sleep", mock.Mock())

    def test_a_window_that_returned_to_its_old_monitor_is_moved_again(self):
        there, here = [window(screen="DP-2")], [window(screen="DP-1")]
        kwin = mock.Mock(**{"run.side_effect": [None, here, here, None, there, there]})
        self.assertEqual(windows.Windows(kwin).act("Notes", "move", "DP-2")["screen"], "DP-2")

    def test_a_closed_window_is_gone(self):
        kwin = mock.Mock(**{"run.side_effect": [None, [window()], []]})
        self.assertIsNone(windows.Windows(kwin).act("Notes", "close"))

    def test_windows_by_application_title_and_id(self):
        opened = [window("Mail — Firefox", "org.mozilla.firefox"), window("firefox.txt"), window("Inbox")]
        found = windows.Windows(SimpleNamespace(run=lambda _script: opened))
        self.assertEqual([each["title"] for each in found.find("firefox")], ["Mail — Firefox", "firefox.txt"])
        self.assertEqual(found.find("Inbox"), opened[2:])

    def test_a_window_in_pixels_of_the_screenshot(self):
        described = WindowControl(Config(), screens(), mock.Mock(), mock.Mock()).describe(window(x=100, y=40))
        self.assertEqual(
            [described[key] for key in ("monitor", "x", "y", "w", "h")], ["left", 50, 20, 500, 400]
        )
        self.assertEqual(described["state"], ["active"])

    def test_applications_by_their_names(self):
        def entry(name: str, more: str = "") -> str:
            return f"[Desktop Entry]\nType=Application\nName={name}\n{more}"

        with tempfile.TemporaryDirectory() as own, tempfile.TemporaryDirectory() as system:
            environment = {"XDG_DATA_HOME": own, "XDG_DATA_DIRS": system}
            for folder, name, text in (
                (own, "calc", entry("Calculator", "Name[pl]=Kalkulator\nKeywords=sums;\n")),
                (own, "hidden", entry("Calculator two", "NoDisplay=true\n")),
                (system, "hidden", entry("Calculator two")),
                (system, "native", entry("Calculator (native)")),
                (system, "broken", "Name=Calculator"),
            ):
                (Path(folder) / "applications").mkdir(exist_ok=True)
                (Path(folder) / "applications" / f"{name}.desktop").write_text(text)
            with mock.patch.dict(os.environ, environment):
                found = [app for _, app in applications.find_apps("calculator", "pl")]
                self.assertEqual([app.id for app in found], ["calc", "native"])
                self.assertEqual(found[0].name, "Kalkulator")
                self.assertEqual(applications.find_apps("kalkulator", "pl")[0][1].id, "calc")


class Buttons(InTemporaryFolder):
    def controls(self, server: str) -> accessibility.Controls:
        launcher = self.folder / "launcher"
        launcher.write_text(f"#!/bin/sh\n{server}\n")
        launcher.chmod(0o755)
        self.replace(paths, "LAUNCHER", launcher)
        controls = accessibility.Controls()
        self.addCleanup(controls.close)
        return controls

    def test_only_what_is_inside_the_window_and_where_it_is_on_the_desktop(self):
        reply = json.dumps({"ok": True, "controls": [control(x=10, y=10), control("Scrolled away", y=5000)]})
        found = self.controls(f"read line; echo '{reply}'; read line").list(window(x=100, bx=90, by=-10))
        self.assertEqual([(each["name"], each["x"], each["y"]) for each in found], [("OK", 100, 0)])

    def test_a_server_that_ends_or_refuses(self):
        for server in ("exit 1", """read line; echo '{"ok": false, "error": "no"}'"""):
            with self.subTest(server), self.assertRaises(accessibility.ControlsError):
                self.controls(server).list(window())

    def test_a_hung_server_is_killed(self):
        controls = self.controls("exec sleep 60")
        with self.assertRaises(accessibility.ControlsError):
            controls._request({"op": "enable"}, timeout=0.2)
        self.assertIsNone(controls._server)


if __name__ == "__main__":
    unittest.main()
