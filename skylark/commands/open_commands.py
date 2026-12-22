import time
from urllib.parse import quote_plus, urlsplit

from skylark.commands.done import Done
from skylark.commands.host import Host
from skylark.commands.window_commands import WindowCommands
from skylark.config import SEARCH_ENGINES, Config
from skylark.desktop.background import in_background
from skylark.desktop.desk import Desk
from skylark.desktop.windows import find_apps
from skylark.i18n import tr
from skylark.matching import same_name

_YOUTUBE_SEARCH = "https://www.youtube.com/results?search_query="
_PAGES_COMPARED = 5
_SURE_SCORE, _CLEAR_LEAD = 0.85, 0.05
_BROWSER_OPENS_SECONDS = 0.6


class OpenCommands:
    def __init__(self, desk: Desk, config: Config, host: Host, windows: WindowCommands) -> None:
        self._desk = desk
        self._config = config
        self._host = host
        self._windows = windows

    def open(self, query: str, monitor: str | None = None, page: bool = False) -> Done | None:
        if not page and not self._is_a_place(query) and (opened := self._open_app(query, monitor)):
            return opened
        return self._open_page(query, monitor)

    def show(self, query: str, monitor: str | None = None) -> Done | None:
        if self._windows.named(query) is None:
            return self.open(query, monitor)
        return self._windows.window(query, "move" if monitor else "focus", monitor)

    def search(self, where: str, query: str) -> Done:
        engine = SEARCH_ENGINES.get(self._config.search_engine, self._config.search_engine)
        self._desk.open_url((_YOUTUBE_SEARCH if where == "youtube" else engine) + quote_plus(query))
        return Done(tr("Searching: {text}", text=query), note=f"searched {where} for “{query}”")

    def _is_a_place(self, query: str) -> bool:
        return any(same_name(query, name) for name in self._config.places)

    def _open_app(self, query: str, monitor: str | None) -> Done | None:
        found = find_apps(query, self._config.user_language, self._config.ui)
        app = next((app for _, app in found if same_name(query, app.name)), None)
        if app is None:
            return None
        self._host.hud.show(tr("Opening: {name}", name=app.name))
        opened = self._desk.open_app(app.id, monitor)
        name = opened["app"]
        shown = (
            tr("Opened: {name}", name=name) if opened.get("window") else tr("{name} is starting", name=name)
        )
        return Done(shown, note=f"opened {name}")

    def _open_page(self, query: str, monitor: str | None) -> Done | None:
        page = self._surely_meant_page(query)
        if page is None:
            return None
        self._desk.open_url(page["url"])
        if monitor:
            in_background("browser to a monitor", lambda: self._move_browser(monitor))
        name = page["title"][:50] or _host(page)
        return Done(tr("Opened: {name}", name=name), note=f"opened the page {page['url'][:120]}")

    def _surely_meant_page(self, query: str) -> dict | None:
        found = self._desk.pages.find(
            query, self._config.places, self._config.browser_history, _PAGES_COMPARED
        )
        sure = [page for page in found if page["score"] >= _SURE_SCORE and _is_called(page, query)]
        if not sure:
            return None
        best = sure[0]
        elsewhere = next((page for page in sure if _host(page) != _host(best)), None)
        return None if elsewhere and best["score"] - elsewhere["score"] < _CLEAR_LEAD else best

    def _move_browser(self, monitor: str) -> None:
        time.sleep(_BROWSER_OPENS_SECONDS)
        if window := self._windows.browser_window():
            self._desk.window(window["id"], "move", monitor)


def _is_called(page: dict, query: str) -> bool:
    return same_name(query, page["title"]) or same_name(query, _host(page).replace(".", " "))


def _host(page: dict) -> str:
    return (urlsplit(page["url"]).hostname or "").removeprefix("www.")
