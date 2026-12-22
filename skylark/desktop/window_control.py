import logging

from skylark import languages
from skylark.config import Config
from skylark.desktop.applications import App, find_apps
from skylark.desktop.errors import DeskError
from skylark.desktop.screens import Screens
from skylark.desktop.web import Web
from skylark.desktop.windows import ACTIONS, Window, Windows, is_called
from skylark.i18n import tr
from skylark.matching import words

log = logging.getLogger("skylark.windows")

STATES = ("active", "minimized", "maximized", "fullscreen")
SIMILAR_MATCH = 0.15


class WindowControl:
    def __init__(self, config: Config, screens: Screens, windows: Windows, web: Web) -> None:
        self._config = config
        self._screens = screens
        self._windows = windows
        self._web = web

    def describe(self, window: Window) -> dict:
        monitor = self._screens.by_output(window["screen"])
        description = {
            "id": window["id"],
            "app": window["app"],
            "title": window["title"][:120],
            "monitor": monitor.alias if monitor else window["screen"],
            "state": [state for state in STATES if window[state]],
        }
        if monitor is None:
            return description
        x, y = monitor.to_image(window["x"], window["y"])
        width, height = round(window["w"] * monitor.scale), round(window["h"] * monitor.scale)
        return {**description, "x": x, "y": y, "w": width, "h": height}

    def all(self) -> dict:
        return {"ok": True, "windows": [self.describe(window) for window in self._windows.list()]}

    def act(self, query: str, action: str, monitor: str | None) -> dict:
        if action not in ACTIONS:
            raise DeskError(f"unknown window action: {action}")
        if action == "move" and not monitor:
            raise DeskError("move: name a monitor")
        best, *others = self._find(query)
        if action == "close" and query not in ("active", best["id"]) and not is_called(best, query):
            raise DeskError(f"“{query}” is only mentioned in the title “{best['title'][:80]}”: not closed")
        after = self._windows.act(best["id"], action, self._output(monitor))
        log.info("window %s: %s (%s)", action, best["app"], monitor or "-")
        return {
            "ok": True,
            "window": self.describe(after) if after else None,
            "others": [self.describe(window) for window in others[:3]],
        }

    def open_app(self, query: str, monitor: str | None, new: bool, wait: float) -> dict:
        output = self._output(monitor)
        app, similar = self._find_app(query)
        running = [] if new else self._windows.of_app((app.id, app.wm_class))
        window = running[0] if running else self._windows.launch(app, wait)
        shown = None
        if window:
            after = self._windows.act(window["id"], "move" if output else "focus", output)
            shown = self.describe(after or window)
        return {
            "ok": True,
            "app": app.name,
            "was_running": bool(running),
            "similar": similar,
            "window": shown,
        }

    def _output(self, monitor: str | None) -> str | None:
        return self._screens.monitor(monitor).name if monitor else None

    def _find(self, query: str) -> list[Window]:
        windows = self._windows.list()
        if query.strip().lower() == "active":
            found = [window for window in windows if window["active"]]
        else:
            found = self._windows.find(query)
        if not found:
            names = "; ".join(f"{window['app']}: {window['title'][:40]}" for window in windows[:12])
            raise DeskError(tr("there is no window “{name}”. Open: {names}", name=query, names=names or "–"))
        return found

    def _find_app(self, query: str) -> tuple[App, list[str]]:
        name = (_means_any_browser(query) and self._chosen_browser_name()) or query
        found = find_apps(name, self._config.user_language, self._config.ui)
        if not found:
            raise DeskError(tr("there is no application “{name}”", name=name))
        best_score, best = found[0]
        similar = [app.name for score, app in found[1:4] if best_score - score < SIMILAR_MATCH]
        return best, similar

    def _chosen_browser_name(self) -> str | None:
        browser = self._web.browser()
        return browser.label if browser else None


def _means_any_browser(query: str) -> bool:
    names = [name for data in languages.every("safety").values() for name in data.get("browser_names", [])]
    return words(query) in [words(name) for name in names]
