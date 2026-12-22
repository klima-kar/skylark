"""Buttons, links and fields of a window by name, read from the accessibility bus (AT-SPI).

Run as a program it is a worker (JSON lines on stdin/stdout, like overlay.py); ``Controls`` is the
daemon's handle on it. WHY a process of its own: a hung application can block an AT-SPI call, and
then only the worker is killed.

Positions come relative to the window's surface; the daemon adds the surface's origin, which KWin
knows (Wayland applications do not know where they are). Qt, GTK, Firefox and Electron/Chromium
applications describe themselves once accessibility is switched on for the session; Firefox and
Chromium look at the switch only when they start.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time

log = logging.getLogger("skylark.a11y")

CLICKABLE = {
    "button", "push button", "toggle button", "check box", "radio button", "menu item", "check menu item",
    "radio menu item", "menu", "link", "page tab", "combo box", "list item", "tree item", "table cell",
    "push button menu", "icon", "slider", "spin button", "switch",
}
EDITABLE = {"entry", "text", "password text", "editbar", "search box", "terminal"}
MAX_NODES = 4000


class ControlsError(Exception):
    pass


class Controls:
    """The daemon's side."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue = queue.Queue()
        self.error: str | None = None

    def _start(self) -> subprocess.Popen:
        if self._proc and self._proc.poll() is None:
            return self._proc
        self._proc = subprocess.Popen(["/usr/bin/python3", "-I", os.path.abspath(__file__)], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
        lines: queue.Queue = queue.Queue()
        self._lines = lines

        def pump(stream) -> None:
            for line in stream:
                lines.put(line)
            lines.put(None)

        threading.Thread(target=pump, args=(self._proc.stdout,), daemon=True, name="a11y").start()
        return self._proc

    def request(self, msg: dict, timeout: float = 4.0) -> dict:
        with self._lock:
            try:
                proc = self._start()
                assert proc.stdin
                proc.stdin.write(json.dumps(msg) + "\n")
                proc.stdin.flush()
                line = self._lines.get(timeout=timeout)
            except (OSError, queue.Empty) as ex:
                self.close()
                from skylark.i18n import tr  # WHY here: this file is a program of its own too, outside the package

                raise ControlsError(tr("the application does not answer when asked for its buttons")) from ex
            if line is None:
                self._proc = None
                from skylark.i18n import tr

                raise ControlsError(tr("reading buttons does not work (is python3-gobject or at-spi2-core missing?)"))
        reply = json.loads(line)
        if not reply.get("ok"):
            raise ControlsError(reply.get("error", "?"))
        return reply

    def warm(self) -> None:
        """Switch accessibility on for the session: applications describe themselves only then."""
        try:
            self.request({"op": "enable"}, timeout=10)
        except ControlsError as ex:
            self.error = str(ex)
            log.warning("controls: %s", ex)

    def list(self, window: dict, quick: bool = False) -> list[dict]:
        """Controls visible in ``window`` (from windows.py), in global desktop coordinates.
        ``quick``: what can be read in under a second, for a check before a click."""
        limit = 0.7 if quick else 2.5
        r = self.request({"op": "list", "pid": window.get("pid") or 0, "title": window["title"], "limit": limit},
                         timeout=1.5 * limit + 2)
        out = []
        for c in r["controls"]:
            c["x"] += window["bx"]
            c["y"] += window["by"]
            cx, cy = c["x"] + c["w"] / 2, c["y"] + c["h"] / 2
            # A page scrolled half out of view still lists its parts.
            if window["x"] <= cx < window["x"] + window["w"] and window["y"] <= cy < window["y"] + window["h"]:
                out.append(c)
        return out

    def press(self, control_id: int) -> None:
        """Press a control without the mouse (its accessibility action)."""
        self.request({"op": "press", "id": control_id})

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2)


# ---- the worker ----------------------------------------------------------------------------


def _worker() -> None:
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, Gio, GLib

    Atspi.set_timeout(400, 1500)
    state = Atspi.StateType
    found: dict[int, object] = {}
    asked: set[int] = set()

    def enable() -> dict:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        where = ("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties")
        on = bus.call_sync(*where, "Get", GLib.Variant("(ss)", ("org.a11y.Status", "IsEnabled")),
                           None, 0, 3000, None).unpack()[0]
        if not on:
            bus.call_sync(*where, "Set", GLib.Variant("(ssv)", ("org.a11y.Status", "IsEnabled", GLib.Variant("b", True))),
                          None, 0, 3000, None)
        return {"ok": True, "was_on": on}

    def frame_of(pid: int, title: str):
        desktop = Atspi.get_desktop(0)
        best, apps = None, 0
        for i in range(desktop.get_child_count()):
            try:
                app = desktop.get_child_at_index(i)
                same = app is not None and pid and app.get_process_id() == pid
                for k in range(min(app.get_child_count(), 40)) if app is not None else ():
                    frame = app.get_child_at_index(k)
                    if frame is None:
                        continue
                    name = (frame.get_name() or "").strip()
                    fits = bool(name) and (name == title.strip() or name in title or title in name)
                    rank = 3 * same + 2 * fits + frame.get_state_set().contains(state.ACTIVE)
                    if (same or fits) and rank and (best is None or rank > best[0]):
                        best = (rank, frame)
                apps += 1
            except GLib.Error:
                continue
        return best[1] if best else None

    silent = {"ok": False, "error": "this window does not describe its buttons (a browser needs one restart after "
                                    "accessibility is switched on; games and some applications never do): use a screenshot and coordinates"}

    def listing(pid: int, title: str, limit: float) -> dict:
        if pid not in asked:
            # Firefox starts collecting positions and states only when somebody asks for them: the
            # first answer after its start lacks some links and fields.
            asked.add(pid)
            if walk(pid, title, limit / 2)["ok"]:
                time.sleep(0.3)
        return walk(pid, title, limit)

    def walk(pid: int, title: str, limit: float) -> dict:
        frame = frame_of(pid, title)
        if frame is None:
            return silent
        found.clear()
        out: list[dict] = []
        stack, nodes, end = [frame], 0, time.monotonic() + limit
        while stack and nodes < MAX_NODES and time.monotonic() < end:
            node = stack.pop()
            nodes += 1
            try:
                st = node.get_state_set()
                if nodes > 1 and not st.contains(state.SHOWING):
                    continue
                role = node.get_role_name()
                edit = role in EDITABLE and (st.contains(state.EDITABLE) or role in ("entry", "password text", "terminal"))
                if role in CLICKABLE or edit:
                    name = (node.get_name() or node.get_description() or "").strip()
                    if not name and edit:
                        name = (Atspi.Accessible.get_attributes(node) or {}).get("placeholder-text", "")
                    box = node.get_extents(Atspi.CoordType.WINDOW)
                    if box.width > 2 and box.height > 2 and (name or edit):
                        c = {"id": nodes, "role": role, "name": " ".join(name.split())[:120], "x": box.x, "y": box.y,
                             "w": box.width, "h": box.height}
                        if edit:
                            c["edit"] = True
                        for flag, s in (("checked", state.CHECKED), ("selected", state.SELECTED), ("focused", state.FOCUSED)):
                            if st.contains(s):
                                c[flag] = True
                        if not st.contains(state.SENSITIVE) and not st.contains(state.ENABLED):
                            c["disabled"] = True
                        found[nodes] = node
                        out.append(c)
                n = min(node.get_child_count(), 600)
                stack.extend(ch for ch in (node.get_child_at_index(i) for i in reversed(range(n))) if ch is not None)
            except GLib.Error:
                continue
        # A browser that ran before the switch lists its frame, but nothing of the page in it.
        return {"ok": True, "controls": out, "nodes": nodes, "complete": not stack} if out else silent

    def press(cid: int) -> dict:
        node = found.get(cid)
        if node is None:
            return {"ok": False, "error": "outdated list of buttons"}
        n = node.get_n_actions()
        if n < 1 or not node.do_action(0):
            return {"ok": False, "error": "this element cannot be pressed"}
        return {"ok": True}

    for line in sys.stdin:
        try:
            msg = json.loads(line)
            op = msg.get("op")
            reply = (enable() if op == "enable" else listing(int(msg.get("pid") or 0), str(msg.get("title") or ""), float(msg.get("limit") or 2.5))
                     if op == "list" else press(int(msg["id"])) if op == "press" else {"ok": False, "error": "op?"})
        except Exception as ex:  # noqa: BLE001 - one bad application must not end the worker
            reply = {"ok": False, "error": f"{type(ex).__name__}: {ex}"}
        print(json.dumps(reply, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    _worker()
