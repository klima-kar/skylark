import re

from skylark.commands.done import Done
from skylark.desktop.desk import Desk
from skylark.desktop.hands import Hands, Refused
from skylark.desktop.windows import Window
from skylark.i18n import tr
from skylark.matching import same_name

_BROWSERS = re.compile(r"firefox|chrome|chromium|brave|vivaldi|edge|librewolf|zen|opera", re.IGNORECASE)
_FURTHEST_STEPS = 100


class WindowCommands:
    def __init__(self, desk: Desk, hands: Hands) -> None:
        self._desk = desk
        self._hands = hands

    def scroll(self, amount: int) -> Done:
        self._act({"action": "scroll", **self._pointer_or_middle(), "amount": amount})
        if abs(amount) > _FURTHEST_STEPS:
            return Done(tr("To the bottom") if amount > 0 else tr("To the top"))
        return Done(tr("Down") if amount > 0 else tr("Up"))

    def window(self, query: str, action: str, monitor: str | None = None) -> Done | None:
        if query == "active":
            return self._change("active", tr("window"), action, monitor)
        window = self.named(query)
        if window is None or (action == "close" and _is_a_page_in_a_browser(window, query)):
            return None
        return self._change(window["id"], window["title"], action, monitor)

    def tab(self, combo: str) -> Done | None:
        active = next((window for window in self._desk.windows.list() if window["active"]), None)
        if active is None or not _BROWSERS.search(_application(active)):
            return None
        self._act({"action": "keys", "combo": combo})
        texts = {
            "ctrl+w": tr("Tab closed"),
            "ctrl+t": tr("New tab"),
            "ctrl+shift+t": tr("Tab reopened"),
            "f5": tr("Reloading"),
            "ctrl+tab": tr("Next tab"),
            "ctrl+shift+tab": tr("Previous tab"),
            "alt+left": tr("Back"),
        }
        return Done(texts[combo])

    def click(self, name: str, kind: str | None = None) -> Done:
        return _clicked(self._hands.click_on(name, role=kind, by_user=True)["name"])

    def number(self, n: int) -> Done:
        return _clicked(self._hands.click_number(n)["name"])

    def numbers(self) -> Done:
        self._hands.show_numbers()
        return Done(tr("Say a number"))

    def clear(self) -> Done:
        self._hands.hide_numbers()
        self._desk.clear()
        return Done(tr("Screen cleared"))

    def named(self, query: str) -> Window | None:
        windows = self._desk.windows.list()
        found = [window for window in windows if same_name(query, _application(window))]
        found = found or [window for window in windows if same_name(query, window["title"])]
        return found[0] if len({window["app"] for window in found}) == 1 else None

    def browser_window(self) -> Window | None:
        return next((window for window in self._desk.windows.list() if _BROWSERS.search(window["app"])), None)

    def _act(self, step: dict) -> None:
        reply = self._hands.act([step], by_user=True)
        if not reply["ok"]:
            raise Refused(reply["error"])

    def _pointer_or_middle(self) -> dict:
        pointer = self._desk.cursor()
        if pointer.get("monitor"):
            return {"monitor": pointer["monitor"], "x": pointer["x"], "y": pointer["y"]}
        monitor = self._desk.current_monitor()
        return {
            "monitor": monitor.alias,
            "x": monitor.w * monitor.scale / 2,
            "y": monitor.h * monitor.scale / 2,
        }

    def _change(self, window: str, title: str, action: str, monitor: str | None) -> Done:
        left = self._desk.window(window, action, monitor).get("window")
        if action == "close" and left:
            return Done(
                tr("The window asks something before it closes"),
                tr("The window asks something before it closes."),
                ok=False,
            )
        texts = {
            "close": tr("Closed"),
            "minimize": tr("Minimized"),
            "maximize": tr("Maximized"),
            "restore": tr("Restored"),
            "fullscreen": tr("Full screen"),
            "left_half": tr("Left half"),
            "right_half": tr("Right half"),
            "move": tr("Moved"),
            "focus": tr("In front"),
        }
        name = (left and left.get("title")) or title
        destination = f" to {monitor}" if monitor else ""
        return Done(f"{texts[action]}: {name[:50]}", note=f"window “{name[:60]}”: {action}{destination}")


def _clicked(name: str) -> Done:
    return Done(tr("Clicked: {name}", name=name[:60]), note=f"clicked “{name[:60]}”")


def _application(window: Window) -> str:
    return f"{window['app']} {window['cls']}"


def _is_a_page_in_a_browser(window: Window, query: str) -> bool:
    return bool(_BROWSERS.search(window["app"])) and not same_name(query, _application(window))
