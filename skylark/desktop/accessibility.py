import json
import logging
import queue
import subprocess
import threading
from collections.abc import Iterable
from typing import Any, NotRequired

from skylark import paths
from skylark.desktop.geometry import Box, center, contains
from skylark.desktop.windows import Window
from skylark.i18n import tr

log = logging.getLogger("skylark.accessibility")

QUICK_SECONDS = 0.7
THOROUGH_SECONDS = 2.5
_THE_END = None


class ControlsError(Exception):
    pass


class Control(Box):
    role: str
    name: str
    edit: NotRequired[bool]
    checked: NotRequired[bool]
    selected: NotRequired[bool]
    focused: NotRequired[bool]
    disabled: NotRequired[bool]


FoundControls = list[Control]


class Controls:
    def __init__(self) -> None:
        self.error: str | None = None
        self._one_at_a_time = threading.Lock()
        self._server: subprocess.Popen | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()

    def warm(self) -> None:
        try:
            self._request({"op": "enable"}, timeout=10)
        except ControlsError as error:
            self.error = str(error)
            log.warning("controls: %s", error)

    def list(self, window: Window, quick: bool = False) -> FoundControls:
        limit = QUICK_SECONDS if quick else THOROUGH_SECONDS
        message = {"op": "list", "pid": window.get("pid") or 0, "title": window["title"], "limit": limit}
        found = self._request(message, timeout=1.5 * limit + 2)["controls"]
        on_the_desktop = [
            {**control, "x": control["x"] + window["bx"], "y": control["y"] + window["by"]}
            for control in found
        ]
        return [control for control in on_the_desktop if contains(window, *center(control))]

    def close(self) -> None:
        server, self._server = self._server, None
        if server and server.poll() is None:
            server.kill()
            server.wait(timeout=2)

    def _request(self, message: dict[str, Any], timeout: float) -> dict[str, Any]:
        with self._one_at_a_time:
            line = self._ask_server(json.dumps(message), timeout)
        reply = json.loads(line)
        if not reply.get("ok"):
            raise ControlsError(reply.get("error", "?"))
        return reply

    def _ask_server(self, line: str, timeout: float) -> str:
        try:
            self._start_server_if_needed().stdin.write(f"{line}\n")
            reply = self._lines.get(timeout=timeout)
        except (OSError, queue.Empty) as error:
            self.close()
            raise ControlsError(tr("the application does not answer when asked for its buttons")) from error
        if reply is _THE_END:
            self.close()
            raise ControlsError(
                tr("reading buttons does not work (is python3-gobject or at-spi2-core missing?)")
            )
        return reply

    def _start_server_if_needed(self) -> subprocess.Popen:
        if self._server and self._server.poll() is None:
            return self._server
        self._server = subprocess.Popen(
            [str(paths.LAUNCHER), "accessibility-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            bufsize=1,
        )
        self._lines = queue.Queue()
        arguments = (self._server.stdout, self._lines)
        threading.Thread(target=_collect, args=arguments, daemon=True, name="accessibility").start()
        return self._server


def _collect(stream: Iterable[str], lines: queue.Queue) -> None:
    for line in stream:
        lines.put(line)
    lines.put(_THE_END)
