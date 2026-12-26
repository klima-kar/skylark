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
from skylark.desktop import (
    accessibility,
    applications,
    keyboard,
    layout,
    media_players,
    pointer,
    sound,
    windows,
)
from skylark.desktop.errors import DeskError
from skylark.desktop.media_players import MediaPlayers
from skylark.desktop.pen import Pen
from skylark.desktop.screens import Bounds, Monitor, Spot, with_aliases
from skylark.desktop.sound import Sound
from skylark.desktop.window_control import WindowControl
from skylark.matching import same_name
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
        pen = Pen(screens(), lambda: overlay)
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

    def test_applications_that_change_are_read_again(self):
        own, system = self.folder / "own/applications", self.folder / "system/applications"
        own.mkdir(parents=True)
        system.mkdir(parents=True)
        self.replace(applications, "_remembered", {})
        folders = {"XDG_DATA_HOME": str(own.parent), "XDG_DATA_DIRS": str(system.parent)}
        self.enterContext(mock.patch.dict(os.environ, folders))

        def write(path: Path, name: str, more: str = "") -> Path:
            path.write_text(f"[Desktop Entry]\nType=Application\nName={name}\n{more}")
            os.utime(path, (0, 0))
            return path

        def found() -> list[str]:
            remembering = applications.find_apps("quokka")
            with mock.patch.object(applications, "_remembered", {}):
                self.assertEqual(remembering, applications.find_apps("quokka"))
            return sorted(app.name for _, app in remembering)

        write(system / "notes.desktop", "Quokka one")
        self.assertEqual(found(), ["Quokka one"])
        added = write(system / "paint.desktop", "Quokka two")
        self.assertEqual(found(), ["Quokka one", "Quokka two"])
        write(added, "Quokka new")
        self.assertEqual(found(), ["Quokka new", "Quokka one"])
        added.unlink()
        self.assertEqual(found(), ["Quokka one"])
        hiding = write(own / "notes.desktop", "Quokka own", "Hidden=true\n")
        self.assertEqual(found(), [])
        hiding.write_text("broken")
        self.assertEqual(found(), ["Quokka one"])
        hiding.unlink()
        hiding.symlink_to(write(self.folder / "old", "Quokka old"))
        self.assertEqual(found(), ["Quokka old"])
        (self.folder / "link").symlink_to(write(self.folder / "new", "Quokka now"))
        (self.folder / "link").replace(hiding)
        self.assertEqual(found(), ["Quokka now"])
        (self.folder / "new").chmod(0)
        found()
        (self.folder / "new").unlink()
        self.assertEqual(found(), ["Quokka one"])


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


class Layouts(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.replace(layout.time, "sleep", mock.Mock())
        self.replace(layout, "SECONDS_TO_STAY_PUT", 0)
        self.replace(layout, "find_apps", lambda _name: [])
        self.started: list[str] = []
        self.replace(layout, "start", self.start)
        self.open: list[dict] = []
        self.next_window = 0
        self.windows = mock.Mock(**{"list.side_effect": lambda: list(self.open)})
        self.windows.place.side_effect = self.place

    def start(self, app: str) -> None:
        self.started.append(app)
        self.next_window += 1
        self.open.append(window(f"new {self.next_window}", app, x=500, y=500))

    def place(self, window_id: str, place: dict) -> None:
        moved = next(each for each in self.open if each["id"] == window_id)
        moved.update({name: value for name, value in place.items() if name != "app"})

    def test_every_window_returns_to_its_place(self):
        self.open = [window("A", "web", x=10), window("B", "web", x=900, screen="DP-2"), window("C", "chat")]
        saved = layout.Layout(self.windows).now()
        self.open = [window("B", "web", x=880, screen="DP-2")]
        self.assertEqual(layout.Layout(self.windows).restore(saved), [])
        self.assertEqual(sorted(self.started), ["chat", "web"])
        places = sorted((each["app"], each["screen"], each["x"]) for each in self.open)
        self.assertEqual(places, [("chat", "DP-1", 0), ("web", "DP-1", 10), ("web", "DP-2", 900)])

    def test_the_window_that_replaces_a_splash_takes_its_place(self):
        saved = [{"app": "chat", "screen": "DP-2", "x": 1, "y": 2, "w": 3, "h": 4}]
        saved[0] |= {"maximized": False, "fullscreen": False}

        def fixed_splash(window_id: str, place: dict) -> None:
            if window_id == "new 1":
                self.open = [window("main", "chat")]
            else:
                self.place(window_id, place)

        self.windows.place.side_effect = fixed_splash
        self.assertEqual(layout.Layout(self.windows).restore(saved), [])
        self.assertEqual(self.started, ["chat"])
        self.assertEqual((self.open[0]["id"], self.open[0]["screen"]), ("main", "DP-2"))

    def test_what_did_not_start_is_reported(self):
        self.replace(layout, "SECONDS_TO_START", 0)
        self.replace(layout, "start", lambda _app: None)
        saved = [window("A", "chat")]
        self.assertEqual(layout.Layout(self.windows).restore(saved), ["chat"])


class NamesOfWindows(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.replace(windows, "names_of", {"org.kde.kcalc": "KCalc Kalkulator"}.get)
        self.chat = window("Asystent / Kalkulator na prawy monitor", "t3code")
        self.calculator = window("KCalc", "org.kde.kcalc", active=False)

    def control(self, *opened: dict) -> WindowControl:
        kwin = SimpleNamespace(run=lambda _script: list(opened))
        return WindowControl(Config(), screens(), windows.Windows(kwin), mock.Mock())

    def test_the_translated_name_of_the_application_comes_first(self):
        found = self.control(self.chat, self.calculator)._find("kalkulator")
        self.assertEqual(found[0]["id"], "KCalc")

    def test_a_word_in_a_title_is_not_enough_to_close(self):
        self.assertRaises(DeskError, self.control(self.chat).act, "kalkulator", "close", None)


class Names(unittest.TestCase):
    def test_inflected_and_split(self):
        for said, name in (
            ("firefoksa", "Firefox"),
            ("kalkulatora", "Kalkulator"),
            ("steama", "Steam"),
            ("you tube", "YouTube"),
            ("discorda", "Discord"),
            ("home assistanta", "Home Assistant"),
        ):
            self.assertTrue(same_name(said, name), said)

    def test_only_similar(self):
        for said, name in (("mapy", "Mail"), ("poczta", "Pogoda"), ("firma", "Firefox"), ("steam", "Stream")):
            self.assertFalse(same_name(said, name), said)


class Volume(InTemporaryFolder):
    def setUp(self):
        super().setUp()
        self.asked = []
        self.replace(sound, "_wpctl", self.wpctl)

    def wpctl(self, *arguments: str) -> str:
        self.asked.append(arguments)
        return "Volume: 0.40 [MUTED]" if arguments[0] == "get-volume" else ""

    def test_the_state_afterwards_is_returned(self):
        self.assertEqual(Sound().do("quieter"), "volume 40%, muted")
        self.assertEqual(self.asked[0], ("set-volume", "-l", "1.0", sound.SPEAKERS, "10%-"))
        Sound().do("volume", 30)
        self.assertEqual(self.asked[2][-1], "30%")

    def test_what_it_cannot_do(self):
        self.assertRaises(DeskError, Sound().do, "volume")
        self.assertRaises(DeskError, Sound().do, "explode")


class Players(unittest.TestCase):
    def setUp(self):
        self.statuses = {
            "phone.kdeconnect": "Playing",
            "video": "Playing",
            "music": "Paused",
            "playerctld": "Playing",
        }
        self.sent = []
        patch = mock.patch.object(media_players, "_call", self.call)
        patch.start()
        self.addCleanup(patch.stop)

    def call(self, service: str, _path: str, _interface: str, method: str, *_arguments: str) -> list:
        prefix = "org.mpris.MediaPlayer2."
        if method == "ListNames":
            return [[prefix + name for name in self.statuses]]
        name = service.removeprefix(prefix)
        if method == "Get":
            return [self.statuses[name]]
        self.sent.append((name, method))
        self.statuses[name] = {"Pause": "Paused", "Play": "Playing"}.get(method, self.statuses[name])
        return []

    def test_the_player_paused_here_plays_again(self):
        players = MediaPlayers()
        self.assertTrue(players.send("Pause"))
        self.assertTrue(players.send("Play"))
        self.assertEqual(self.sent, [("video", "Pause"), ("video", "Play")])

    def test_nothing_to_play(self):
        self.statuses = {"playerctld": "Playing"}
        self.assertFalse(MediaPlayers().send("Pause"))


if __name__ == "__main__":
    unittest.main()
