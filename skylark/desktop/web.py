import logging
import time
from typing import Any
from urllib.parse import urlsplit

from skylark.config import Config
from skylark.desktop import browser
from skylark.desktop.background import in_background
from skylark.desktop.browser import Browser
from skylark.desktop.errors import DeskError
from skylark.desktop.pages import Pages
from skylark.desktop.windows import Windows
from skylark.i18n import tr

log = logging.getLogger("skylark.web")

SCHEMES = ("http://", "https://", "file://", "about:")
SECONDS_FOR_THE_BROWSER_TO_TAKE_THE_PAGE = 0.15
SURE_MATCH = 0.85
CLEAR_LEAD = 0.1
NEVER_VISITED = (
    "The user has never visited this site. Fine if the address came from a search or the "
    "user; if you guessed it, look the real one up with find_page."
)


class Web:
    def __init__(self, config: Config, windows: Windows) -> None:
        self._config = config
        self._windows = windows
        self.pages = Pages()

    def browser(self, name: str | None = None) -> Browser | None:
        try:
            return browser.pick(name or self._config.browser)
        except ValueError as error:
            raise DeskError(str(error)) from error

    def open(self, address: str, browser_name: str | None = None) -> dict:
        url = address.strip()
        if not url.startswith(SCHEMES):
            raise DeskError(tr("not a valid address: {url}", url=address))
        chosen = self.browser(browser_name)
        label = browser.open_url(url, chosen)
        log.info("open_url (%s): %s", label, url[:120])
        if chosen:
            in_background("front", lambda: self._bring_to_front(chosen))
        reply = {"ok": True, "url": url, "browser": label}
        return {**reply, "note": NEVER_VISITED} if self._is_new(url) else reply

    def find(self, query: str, limit: int, open_best: bool, browser_name: str | None) -> dict:
        found = self.pages.find(query, self._config.places, self._config.browser_history, limit)
        reply: dict[str, Any] = {"ok": True, "pages": found}
        if open_best and _clearly_wins(found):
            reply["opened"] = self.open(found[0]["url"], browser_name)
        return reply

    def _is_new(self, url: str) -> bool:
        history_known = self._config.browser_history and url.startswith("http")
        return history_known and not self.pages.knows_host(url)

    def _bring_to_front(self, chosen: Browser) -> None:
        time.sleep(SECONDS_FOR_THE_BROWSER_TO_TAKE_THE_PAGE)
        self._windows.raise_app((*chosen.desktop_ids, chosen.name, *chosen.commands))


def _clearly_wins(found: list[dict]) -> bool:
    if not found or found[0]["score"] < SURE_MATCH:
        return False
    best = found[0]
    other_sites = [page for page in found if _site(page) != _site(best)]
    return not other_sites or best["score"] - other_sites[0]["score"] >= CLEAR_LEAD


def _site(page: dict) -> str | None:
    return urlsplit(page["url"]).hostname
