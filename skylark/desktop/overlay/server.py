import itertools
import json
import logging
import os
import signal
import sys
import threading
import time
from functools import partial
from typing import NoReturn

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication

from skylark.desktop.overlay.catalog import create_items
from skylark.desktop.overlay.fields import Fields, RequestError
from skylark.desktop.overlay.protocol import SCREENS_VARIABLE, Message
from skylark.desktop.overlay.scene import Group, Scene
from skylark.desktop.overlay.stage import Stage

log = logging.getLogger("skylark.overlay")

FRAME_MILLISECONDS = 33
DEFAULT_SECONDS = 8
LONGEST_SECONDS = 86400


def run() -> NoReturn:
    logging.basicConfig(format="%(asctime)s %(name)s: %(message)s")
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    os.environ["QT_WAYLAND_SHELL_INTEGRATION"] = "layer-shell"
    application = QApplication(sys.argv[:1])
    application.setApplicationName("skylark-overlay")
    application.setQuitOnLastWindowClosed(False)
    wanted = [name for name in os.environ.get(SCREENS_VARIABLE, "").split(",") if name]
    server = Server(application, wanted)
    server.start()
    _exit_without_waiting_for_reader(application.exec())


def _exit_without_waiting_for_reader(code: int) -> NoReturn:
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    finally:
        os._exit(code)


class Server(QObject):
    def __init__(self, application: QApplication, wanted_screens: list[str]) -> None:
        super().__init__()
        self._application = application
        self._scene = Scene()
        self._stage = Stage(application, wanted_screens, self._scene)
        self._group_numbers = itertools.count(1)
        self._animation = QTimer(self)
        self._animation.setInterval(FRAME_MILLISECONDS)
        self._animation.timeout.connect(self._advance)
        self._requests = _StandardInput()
        self._requests.line.connect(self._answer)
        self._requests.ended.connect(application.quit)

    def start(self) -> None:
        screens = [
            {
                "name": name,
                "x": int(area.x()),
                "y": int(area.y()),
                "w": int(area.width()),
                "h": int(area.height()),
            }
            for name, area in self._stage.screens.areas.items()
        ]
        self._send({"event": "ready", "screens": screens})
        self._requests.start()

    def _answer(self, line: bytes) -> None:
        if not line.strip():
            return
        request = None
        try:
            request = json.loads(line)
            reply = self._handle(request)
        except RequestError as error:
            reply = {"ok": False, "error": str(error)}
        except ValueError as error:
            reply = {"ok": False, "error": f"bad JSON: {error}"}
        except Exception as error:
            log.exception("a request failed")
            reply = {"ok": False, "error": f"internal error: {error}"}
        if not isinstance(request, dict):
            request = {}
        if "id" in request:
            reply["id"] = request["id"]
        self._send(reply)
        if request.get("op") == "quit":
            self._application.quit()

    def _send(self, message: Message) -> None:
        try:
            print(json.dumps(message, ensure_ascii=False), flush=True)
        except (OSError, ValueError):
            self._application.quit()

    def _handle(self, request: Message) -> Message:
        if not isinstance(request, dict):
            raise RequestError("request must be a JSON object")
        match request.get("op"):
            case "show":
                return self._show(request)
            case "clear":
                self._scene.fade_out(time.monotonic(), Fields(request).text("tag"))
                self._animation.start()
                return {"ok": True}
            case "veil":
                return self._veil(Fields(request).flag("on"))
            case "ping" | "quit":
                return {"ok": True}
            case unknown:
                raise RequestError(f"unknown op {unknown!r}")

    def _show(self, request: Message) -> Message:
        screens = self._stage.screens
        if not screens.areas:
            raise RequestError("no screens to draw on")
        fields = Fields(request)
        seconds = fields.number("seconds", DEFAULT_SECONDS, low=0, high=LONGEST_SECONDS)
        replace = request.get("replace", True)
        if not isinstance(replace, bool):
            raise RequestError("'replace' must be true or false")
        items = create_items(request.get("items"), screens)
        now = time.monotonic()
        group = Group(next(self._group_numbers), items, fields.text("tag"), now)
        if group.tag:
            self._stage.repaint(self._scene.take_over_tag(group))
        elif replace:
            self._scene.fade_out(now)
        self._scene.add(group)
        if seconds:
            QTimer.singleShot(int(seconds * 1000), partial(self._expire, group.number))
        self._stage.update_visibility()
        self._stage.repaint([group.bounds])
        self._animation.start()
        return {"ok": True, "group": group.number}

    def _expire(self, group_number: int) -> None:
        self._scene.expire(group_number, time.monotonic())
        self._animation.start()

    def _veil(self, hidden: bool) -> Message:
        self._scene.hud_hidden = hidden
        self._stage.update_visibility()
        self._stage.repaint(self._scene.hud_areas)
        return {"ok": True, "hidden": bool(self._scene.hud_areas)}

    def _advance(self) -> None:
        self._stage.repaint(self._scene.advance(time.monotonic()))
        self._stage.update_visibility()
        if not self._scene.moving:
            self._animation.stop()


class _StandardInput(QObject):
    line = pyqtSignal(bytes)
    ended = pyqtSignal()

    def start(self) -> None:
        threading.Thread(target=self._read, name="stdin", daemon=True).start()

    def _read(self) -> None:
        try:
            for line in sys.stdin.buffer:
                self.line.emit(line)
        except (OSError, ValueError):
            log.exception("reading standard input failed")
        self.ended.emit()
