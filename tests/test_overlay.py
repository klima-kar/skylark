import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path(__file__).parent.parent))

from PyQt6.QtCore import QRect, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QRegion
from PyQt6.QtWidgets import QApplication

from skylark import icons
from skylark.desktop.hud import Hud
from skylark.desktop.overlay import client
from skylark.desktop.overlay.catalog import ITEM_TYPES, create_items
from skylark.desktop.overlay.fields import RequestError
from skylark.desktop.overlay.geometry import Screens, grown
from skylark.desktop.overlay.scene import FADE_IN_SECONDS, FADE_OUT_SECONDS, Group, Scene
from skylark.desktop.overlay.window import OverlayWindow

application = QApplication.instance() or QApplication(["tests"])

LEFT, RIGHT = QRectF(0, 0, 800, 600), QRectF(800, 100, 640, 480)
SCREENS = Screens({"left": LEFT, "right": RIGHT})
RECTANGLE = {"x": 100, "y": 100, "w": 200, "h": 80}
VALID = {
    "text": {"text": "Hello"},
    "circle": {"x": 100, "y": 100, "label": "here"},
    "box": {**RECTANGLE, "label": "here"},
    "arrow": {"x1": 50, "y1": 50, "x2": 300, "y2": 200, "label": "here"},
    "highlight": {**RECTANGLE, "label": "here"},
    "svg": {**RECTANGLE, "svg": '<circle cx="50" cy="50" r="40" fill="red"/>', "view": [100, 100]},
    "cursor": {"x": 100, "y": 100},
    "status": {"text": "Listening", "sub": "to you", "busy": True},
}
INVALID = {
    "missing 'x'": {"type": "circle", "y": 1},
    "'x' must be a number": {"type": "circle", "x": True, "y": 1},
    "'y' out of range": {"type": "circle", "x": 1, "y": 1e9},
    "'w' out of range": {"type": "box", "x": 1, "y": 1, "w": 0, "h": 5},
    "unknown color 'nope'": {"type": "cursor", "x": 1, "y": 1, "color": "nope"},
    "text: 'text' is empty": {"type": "text", "text": " "},
    "text: 'text' is too long": {"type": "text", "text": "a" * 5000},
    "text: unknown anchor 'middle'": {"type": "text", "text": "a", "x": 1, "y": 1, "anchor": "middle"},
    "text: unknown screen 'tv'": {"type": "text", "text": "a", "screen": "tv"},
    "status: 'text' is empty": {"type": "status"},
    "arrow: too short": {"type": "arrow", "x1": 1, "y1": 1, "x2": 2, "y2": 2},
    "svg: not valid SVG": {"type": "svg", **RECTANGLE, "svg": "<g"},
    "svg: DOCTYPE and CDATA are not allowed": {"type": "svg", **RECTANGLE, "svg": "<!DOCTYPE svg>"},
    "unknown type 'star'": {"type": "star"},
}


def items(kind: str, **fields):
    return create_items([{"type": kind, **VALID[kind], **fields}], SCREENS)


def group(kind: str = "box", number: int = 1, tag: str = "", shown_at: float = 0.0, **fields) -> Group:
    return Group(number, items(kind, **fields), tag, shown_at)


def scene_of(*groups: Group) -> Scene:
    scene = Scene()
    for each in groups:
        scene.add(each)
    return scene


def picture(scene: Scene, now: float, screen: QRectF = LEFT, dirty: QRegion | None = None) -> QImage:
    image = QImage(int(screen.width()), int(screen.height()), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.translate(-screen.topLeft())
    scene.paint(painter, screen, now, QRegion(screen.toRect()) if dirty is None else dirty)
    painter.end()
    return image


BLANK = picture(Scene(), 0)


class Items(unittest.TestCase):
    def test_every_kind_paints_inside_its_bounds(self):
        self.assertEqual(VALID.keys(), ITEM_TYPES.keys())
        for kind in VALID:
            with self.subTest(kind):
                painted = group(kind)
                image = picture(scene_of(painted), now=1)
                self.assertNotEqual(image, BLANK)
                painter = QPainter(image)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
                painter.fillRect(painted.bounds.adjusted(-2, -2, 2, 2), Qt.GlobalColor.black)
                painter.end()
                self.assertEqual(image, BLANK)

    def test_wrong_fields_are_refused_with_a_reason(self):
        for reason, description in INVALID.items():
            with self.subTest(reason), self.assertRaises(RequestError) as caught:
                create_items([description], SCREENS)
            self.assertIn(reason, str(caught.exception))

    def test_wrong_lists_are_refused(self):
        for descriptions in (None, [], {}, ["text"], [{"type": "cursor", "x": 1, "y": 1}] * 65):
            with self.subTest(descriptions), self.assertRaises(RequestError):
                create_items(descriptions, SCREENS)

    def test_bubble_stays_on_its_screen(self):
        shadow = 12
        for x, y in ((0, 0), (799, 599), (801, 101), (5000, 5000)):
            for anchor in ("auto", "above", "below", "left", "right"):
                with self.subTest(x=x, y=y, anchor=anchor):
                    bounds = group("text", text="word " * 30, x=x, y=y, anchor=anchor).bounds
                    self.assertTrue(
                        any(grown(area, shadow).contains(bounds) for area in SCREENS.areas.values())
                    )

    def test_status_goes_to_the_named_screen_or_the_first(self):
        self.assertTrue(RIGHT.contains(group("status", screen="right").bounds))
        self.assertTrue(LEFT.contains(group("status", screen="unplugged").bounds))


class PartialRepaint(unittest.TestCase):
    def test_painting_area_by_area_gives_the_full_picture(self):
        for kind in VALID:
            with self.subTest(kind):
                under_the_pill = group("box", number=2, x=350, y=30)
                scene = scene_of(group(kind), under_the_pill, group("status", number=3))
                image = QImage(BLANK)
                painter = QPainter(image)
                for x in range(0, 800, 40):
                    for y in range(0, 600, 40):
                        area = QRect(x, y, 40, 40)
                        painter.setClipRect(area)
                        scene.paint(painter, LEFT, 1, QRegion(area))
                painter.end()
                self.assertEqual(image, picture(scene, 1))

    def test_items_away_from_the_area_are_left_out(self):
        scene = scene_of(group("box"), group("cursor", number=2))
        self.assertEqual(picture(scene, 1, dirty=QRegion(700, 500, 50, 50)), BLANK)

    def test_highlight_dims_a_screen_that_grew_since_it_was_shown(self):
        grown_screen = QRectF(0, 0, 900, 600)
        image = picture(scene_of(group("highlight")), 1, grown_screen, QRegion(850, 500, 20, 20))
        self.assertEqual(image.pixelColor(860, 510).alpha(), 115)

    def test_a_window_reports_the_area_where_its_screen_is(self):
        areas = []
        window = OverlayWindow(application.primaryScreen(), lambda *arguments: areas.append(arguments[3]))
        self.addCleanup(window.deleteLater)
        window.appear()
        application.processEvents()
        window.area = QRectF(800, 100, 640, 480)
        window.repaint(10, 20, 30, 40)
        self.assertEqual(areas[-1], QRegion(810, 120, 30, 40))


class Fading(unittest.TestCase):
    def test_fades_in_and_out(self):
        faded = group()
        self.assertEqual([faded.opacity(0), faded.opacity(FADE_IN_SECONDS)], [0, 1])
        faded.fade_out(1)
        self.assertEqual([faded.opacity(1), faded.opacity(1 + FADE_OUT_SECONDS)], [1, 0])

    def test_fading_out_starts_from_the_current_opacity(self):
        faded = group()
        before = faded.opacity(0.05)
        faded.fade_out(0.05)
        self.assertLessEqual(faded.opacity(0.1), before)

    def test_repainted_once_more_when_fully_opaque(self):
        shown = group()
        scene = scene_of(shown)
        self.assertEqual(scene.advance(FADE_IN_SECONDS - 0.01), [shown.bounds])
        self.assertTrue(scene.moving)
        self.assertEqual(scene.advance(FADE_IN_SECONDS + 0.01), [shown.bounds])
        self.assertFalse(scene.moving)
        self.assertEqual(scene.advance(1), [])

    def test_animated_items_keep_moving(self):
        scene = scene_of(group("circle"))
        scene.advance(1)
        self.assertTrue(scene.moving)
        self.assertNotEqual(picture(scene, 1), picture(scene, 1.2))

    def test_faded_groups_are_removed(self):
        scene = scene_of(group(number=1), group(number=2))
        scene.expire(1, now=1)
        scene.advance(1 + FADE_OUT_SECONDS)
        self.assertEqual(picture(scene, 2), picture(scene_of(group()), 2))


class Tags(unittest.TestCase):
    def test_same_tag_replaces_without_a_new_fade(self):
        old, new = group("status", tag="hud"), group("status", number=2, tag="hud", shown_at=5, text="Next")
        scene = scene_of(old)
        self.assertEqual(scene.take_over_tag(new), [old.bounds])
        scene.add(new)
        self.assertEqual(new.opacity(5), 1)
        self.assertEqual(scene.hud_areas, [new.bounds])

    def test_a_fading_group_is_replaced_with_a_new_fade(self):
        old, new = group(tag="numbers"), group(number=2, tag="numbers", shown_at=5)
        old.fade_out(4.9)
        scene_of(old).take_over_tag(new)
        self.assertEqual(new.opacity(5), 0)

    def test_clearing_everything_leaves_the_hud(self):
        drawing, numbers, hud = group(), group(tag="numbers"), group("status", tag="hud")
        scene_of(drawing, numbers, hud).fade_out(now=1)
        self.assertEqual([each.fading_since for each in (drawing, numbers, hud)], [1, 1, None])

    def test_clearing_a_tag_leaves_the_rest(self):
        drawing, hud = group(), group("status", tag="hud")
        scene_of(drawing, hud).fade_out(now=1, tag="hud")
        self.assertEqual([each.fading_since for each in (drawing, hud)], [None, 1])

    def test_veiled_hud_is_not_painted(self):
        scene = scene_of(group("status", tag="hud"))
        self.assertTrue(scene.visible_on(LEFT))
        scene.hud_hidden = True
        self.assertFalse(scene.visible_on(LEFT))
        self.assertEqual(picture(scene, 1), BLANK)


class Highlights(unittest.TestCase):
    def test_only_the_newest_is_drawn(self):
        old, new = group("highlight"), group("highlight", number=2, x=400, y=300)
        self.assertEqual(picture(scene_of(old, new), 1), picture(scene_of(new), 1))

    def test_a_steady_one_wins_over_a_newer_fading_one(self):
        steady, fading = group("highlight"), group("highlight", number=2, x=400, y=300)
        fading.fade_out(1)
        self.assertEqual(picture(scene_of(steady, fading), 1.1), picture(scene_of(steady), 1.1))


class Process(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        log = mock.patch.object(client, "LOG_FILE", Path(folder.name) / "overlay.log")
        log.start()
        self.addCleanup(log.stop)
        self.overlay = client.OverlayClient()
        self.addCleanup(self.overlay.close)

    def test_answers_and_survives_wrong_requests(self):
        self.assertFalse(self.overlay.alive)
        self.assertEqual(self.overlay.show([VALID["cursor"] | {"type": "cursor"}]), {"ok": True, "group": 1})
        self.assertFalse(self.overlay.show([{"type": "star"}])["ok"])
        self.assertEqual(self.overlay.request({"op": "dance", "id": 7})["id"], 7)
        self.assertEqual(self.overlay.request({"op": "veil", "on": True}), {"ok": True, "hidden": False})
        self.overlay.show([VALID["status"] | {"type": "status"}], tag="hud")
        self.assertEqual(self.overlay.request({"op": "veil", "on": False}), {"ok": True, "hidden": True})
        self.assertEqual(self.overlay.clear(), {"ok": True})

    def test_starts_again_after_a_crash(self):
        self.overlay.start()
        self.overlay._server._process.kill()
        self.overlay._server._process.wait()
        self.assertEqual(self.overlay.clear(), {"ok": True})

    def test_a_missing_program_is_reported(self):
        with mock.patch.object(client.paths, "LAUNCHER", Path("/nowhere/skylark")):
            self.assertFalse(self.overlay.clear()["ok"])
            self.assertRaises(client.OverlayError, self.overlay.start)

    def test_the_client_needs_no_qt(self):
        script = "import sys, skylark.desktop.overlay; sys.exit('PyQt6' in sys.modules)"
        root = Path(__file__).parent.parent
        self.assertEqual(subprocess.run([sys.executable, "-c", script], cwd=root, check=False).returncode, 0)


class Pill(unittest.TestCase):
    def test_only_the_newest_state_is_shown_and_keeps_the_wish_to_move(self):
        overlay, free, seen = mock.Mock(), threading.Event(), threading.Event()
        overlay.show.side_effect = lambda *_, **__: (seen.set(), {"ok": True})[1]
        screens = iter(("left", "right"))
        first_asked = threading.Event()

        def busy_overlay():
            first_asked.set()
            free.wait(5)
            return overlay

        hud = Hud(busy_overlay, lambda: next(screens))
        hud.hide()
        first_asked.wait(5)
        hud.show("one", here=True)
        hud.show("two", kind="ok")
        free.set()
        self.assertTrue(seen.wait(5))
        ((pill,),), options = overlay.show.call_args
        self.assertEqual((pill["text"], pill["screen"], options["tag"]), ("two", "left", "hud"))
        self.assertEqual(overlay.show.call_count, 1)

    def test_disabled(self):
        hud = Hud(lambda: None, lambda: "left", enabled=lambda: False)
        hud.show("one")
        self.assertEqual(hud.shown, "")


class Icons(unittest.TestCase):
    def test_states_look_different(self):
        white = QColor("white")
        states = [
            icons.idle(white, None, loading=False),
            icons.idle(white, "gpu", loading=False),
            icons.idle(white, "cpu", loading=False),
            icons.idle(white, None, loading=True),
            icons.recording(0.3, 0.2),
            icons.recording(0.3, 0.2, icons.TEAL),
            icons.working(0.2),
            icons.paused(),
            icons.error(white),
        ]
        images = [icon.pixmap(64, 64).toImage() for icon in states]
        for index, image in enumerate(images):
            self.assertNotIn(image, images[:index])

    def test_logo_files_are_up_to_date(self):
        with tempfile.TemporaryDirectory() as folder:
            icons.write_logo_files(Path(folder))
            for name in ("logo.svg", "mark.svg"):
                committed = Path(__file__).parent.parent / "assets" / name
                self.assertEqual((Path(folder) / name).read_text(), committed.read_text())


if __name__ == "__main__":
    unittest.main()
