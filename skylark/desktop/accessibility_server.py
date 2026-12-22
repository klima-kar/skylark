import importlib
import json
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import gi
from gi.repository import Gio, GLib


def _bindings(namespace: str, version: str) -> Any:
    gi.require_version(namespace, version)
    return importlib.import_module(f"gi.repository.{namespace}")


Atspi = _bindings("Atspi", "2.0")

CLICKABLE = {
    "button",
    "push button",
    "toggle button",
    "check box",
    "radio button",
    "menu item",
    "check menu item",
    "radio menu item",
    "menu",
    "link",
    "page tab",
    "combo box",
    "list item",
    "tree item",
    "table cell",
    "push button menu",
    "icon",
    "slider",
    "spin button",
    "switch",
}
ALWAYS_EDITABLE = {"entry", "password text", "terminal"}
SOMETIMES_EDITABLE = {"text", "editbar", "search box"}
FLAGS = {
    "checked": Atspi.StateType.CHECKED,
    "selected": Atspi.StateType.SELECTED,
    "focused": Atspi.StateType.FOCUSED,
}
MOST_NODES = 4000
MOST_CHILDREN = 600
MOST_WINDOWS_OF_AN_APPLICATION = 40
LONGEST_NAME = 120
SMALLEST_SIZE = 2
DEFAULT_LIMIT_SECONDS = 2.5
CALL_TIMEOUT_MS, STARTUP_TIMEOUT_MS = 400, 1500
BUS_TIMEOUT_MS = 3000
SECONDS_FOR_FIREFOX_TO_COLLECT_ITS_STATES = 0.3
NOT_DESCRIBED = (
    "this window does not describe its buttons (a browser needs one restart after "
    "accessibility is switched on; games and some applications never do): use a screenshot and coordinates"
)

Reply = dict[str, Any]
Control = dict[str, Any]


class NotDescribed(Exception):
    def __init__(self) -> None:
        super().__init__(NOT_DESCRIBED)


def serve() -> None:
    Atspi.set_timeout(CALL_TIMEOUT_MS, STARTUP_TIMEOUT_MS)
    reader = Reader()
    for line in sys.stdin:
        print(json.dumps(_answer(reader, line), ensure_ascii=False), flush=True)


def _answer(reader: "Reader", line: str) -> Reply:
    try:
        match json.loads(line):
            case {"op": "enable"}:
                return {"ok": True, "was_on": enable()}
            case {"op": "list", **details}:
                limit = float(details.get("limit") or DEFAULT_LIMIT_SECONDS)
                title = str(details.get("title") or "")
                return {"ok": True, "controls": reader.read(int(details.get("pid") or 0), title, limit)}
            case _:
                return {"ok": False, "error": "op?"}
    except NotDescribed as error:
        return {"ok": False, "error": str(error)}
    except Exception as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}


def enable() -> bool:
    status = ("org.a11y.Status", "IsEnabled")
    was_on = _accessibility_bus("Get", GLib.Variant("(ss)", status)).unpack()[0]
    if not was_on:
        _accessibility_bus("Set", GLib.Variant("(ssv)", (*status, GLib.Variant("b", True))))
    return was_on


def _accessibility_bus(method: str, arguments: GLib.Variant) -> GLib.Variant:
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    address = ("org.a11y.Bus", "/org/a11y/bus", "org.freedesktop.DBus.Properties")
    return bus.call_sync(*address, method, arguments, None, Gio.DBusCallFlags.NONE, BUS_TIMEOUT_MS, None)


class Reader:
    def __init__(self) -> None:
        self._asked_before: set[int] = set()

    def read(self, pid: int, title: str, limit: float) -> list[Control]:
        if pid not in self._asked_before:
            self._asked_before.add(pid)
            self._make_firefox_collect_its_states(pid, title, limit / 2)
        return _read_window(pid, title, limit)

    @staticmethod
    def _make_firefox_collect_its_states(pid: int, title: str, limit: float) -> None:
        try:
            _read_window(pid, title, limit)
        except NotDescribed:
            return
        time.sleep(SECONDS_FOR_FIREFOX_TO_COLLECT_ITS_STATES)


@dataclass
class _Walk:
    unvisited: list[Any]
    deadline: float
    visited: int = 0
    controls: list[Control] = field(default_factory=list)

    @property
    def may_go_on(self) -> bool:
        return bool(self.unvisited) and self.visited < MOST_NODES and time.monotonic() < self.deadline

    def step(self) -> None:
        node = self.unvisited.pop()
        self.visited += 1
        states = node.get_state_set()
        is_the_window = self.visited == 1
        if not is_the_window and not states.contains(Atspi.StateType.SHOWING):
            return
        if control := _control(node, states):
            self.controls.append(control)
        self.unvisited.extend(_children_last_first(node))


def _read_window(pid: int, title: str, limit: float) -> list[Control]:
    window = _find_window(pid, title)
    if window is None:
        raise NotDescribed
    walk = _Walk([window], time.monotonic() + limit)
    while walk.may_go_on:
        try:
            walk.step()
        except GLib.Error:
            continue
    if not walk.controls:
        raise NotDescribed
    return walk.controls


def _children_last_first(node: Any) -> list[Any]:
    count = min(node.get_child_count(), MOST_CHILDREN)
    children = [node.get_child_at_index(index) for index in reversed(range(count))]
    return [child for child in children if child is not None]


def _control(node: Any, states: Any) -> Control | None:
    role = node.get_role_name()
    editable = role in ALWAYS_EDITABLE or (
        role in SOMETIMES_EDITABLE and states.contains(Atspi.StateType.EDITABLE)
    )
    if role not in CLICKABLE and not editable:
        return None
    name = _name(node, editable)
    box = node.get_extents(Atspi.CoordType.WINDOW)
    if min(box.width, box.height) <= SMALLEST_SIZE or not (name or editable):
        return None
    flags = {flag: True for flag, state in FLAGS.items() if states.contains(state)}
    if editable:
        flags["edit"] = True
    if _is_disabled(states):
        flags["disabled"] = True
    place = {"x": box.x, "y": box.y, "w": box.width, "h": box.height}
    return {"role": role, "name": " ".join(name.split())[:LONGEST_NAME], **place, **flags}


def _name(node: Any, editable: bool) -> str:
    name = (node.get_name() or node.get_description() or "").strip()
    if name or not editable:
        return name
    return (Atspi.Accessible.get_attributes(node) or {}).get("placeholder-text", "")


def _is_disabled(states: Any) -> bool:
    return not states.contains(Atspi.StateType.SENSITIVE) and not states.contains(Atspi.StateType.ENABLED)


def _find_window(pid: int, title: str) -> Any | None:
    best, best_rank = None, 0
    for rank, window in _candidates(pid, title.strip()):
        if rank > best_rank:
            best, best_rank = window, rank
    return best


def _candidates(pid: int, title: str) -> Iterator[tuple[int, Any]]:
    desktop = Atspi.get_desktop(0)
    for index in range(desktop.get_child_count()):
        try:
            yield from _windows_of(desktop.get_child_at_index(index), pid, title)
        except GLib.Error:
            continue


def _windows_of(application: Any | None, pid: int, title: str) -> Iterator[tuple[int, Any]]:
    if application is None:
        return
    same_process = bool(pid) and application.get_process_id() == pid
    for index in range(min(application.get_child_count(), MOST_WINDOWS_OF_AN_APPLICATION)):
        window = application.get_child_at_index(index)
        if window is None:
            continue
        name = (window.get_name() or "").strip()
        same_title = bool(name) and (name in title or title in name)
        if same_process or same_title:
            active = window.get_state_set().contains(Atspi.StateType.ACTIVE)
            yield 3 * same_process + 2 * same_title + active, window
