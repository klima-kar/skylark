import json
import shutil
import sqlite3
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Iterator
from configparser import ConfigParser
from configparser import Error as InvalidIni
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar, Self

from skylark.desktop.browser import BROWSERS, Family
from skylark.paths import STATE_DIR

_FIREFOX_PAGES = """
    SELECT place.url, place.title, place.visit_count, place.last_visit_date / 1e6,
           (SELECT coalesce(bookmark.title, '') FROM moz_bookmarks bookmark
            WHERE bookmark.fk = place.id AND bookmark.type = 1 LIMIT 1)
    FROM moz_places place
    WHERE place.url LIKE 'http%' AND (place.visit_count > 0 OR place.foreign_count > 0)
"""
_SECONDS_FROM_1601_TO_1970 = 11644473600
_CHROME_HISTORY = f"""
    SELECT url, title, visit_count, last_visit_time / 1e6 - {_SECONDS_FROM_1601_TO_1970}
    FROM urls WHERE hidden = 0 AND url LIKE 'http%'
"""


@dataclass(frozen=True, slots=True)
class Page:
    url: str
    title: str
    visits: int = 0
    last_visit: float = 0.0
    bookmark: str | None = None


@dataclass(frozen=True)
class Profile(ABC):
    FILES: ClassVar[tuple[str, ...]]

    browser: str
    folder: Path

    @classmethod
    @abstractmethod
    def all_in(cls, root: Path, browser: str) -> list[Self]: ...

    @abstractmethod
    def pages(self) -> list[Page]: ...

    def state(self) -> tuple[tuple[int, int] | None, ...]:
        return tuple(_modified_and_size(self.folder / name) for name in self.FILES)


class FirefoxProfile(Profile):
    FILES = ("places.sqlite", "places.sqlite-wal")

    @classmethod
    def all_in(cls, root: Path, browser: str) -> list[Self]:
        folders = [root / name for name in _firefox_profile_names(root / "profiles.ini")]
        return [cls(browser, folder) for folder in folders if (folder / "places.sqlite").exists()]

    def pages(self) -> list[Page]:
        rows = _query(self.folder / "places.sqlite", _FIREFOX_PAGES)
        return [
            Page(url, title or "", visits or 0, last_visit or 0.0, bookmark)
            for url, title, visits, last_visit, bookmark in rows
        ]


class ChromeProfile(Profile):
    FILES = ("History", "Bookmarks")

    @classmethod
    def all_in(cls, root: Path, browser: str) -> list[Self]:
        folders = [root / "Default", *sorted(root.glob("Profile *"))]
        return [
            cls(browser, folder)
            for folder in folders
            if (folder / "History").exists() or (folder / "Bookmarks").exists()
        ]

    def pages(self) -> list[Page]:
        bookmarks = dict(_chrome_bookmarks(self.folder / "Bookmarks"))
        pages = {url: Page(url, "", bookmark=name) for url, name in bookmarks.items()}
        for url, title, visits, last_visit in self._history():
            pages[url] = Page(url, title or "", visits or 0, max(0.0, last_visit or 0.0), bookmarks.get(url))
        return list(pages.values())

    def _history(self) -> list[tuple]:
        history = self.folder / "History"
        return _query(history, _CHROME_HISTORY) if history.exists() else []


_FAMILIES: dict[Family, type[Profile]] = {Family.FIREFOX: FirefoxProfile, Family.CHROME: ChromeProfile}


def every_profile() -> list[Profile]:
    return [
        profile
        for browser in BROWSERS
        for root in browser.profile_roots
        for profile in _FAMILIES[browser.family].all_in(root, browser.label)
    ]


def _modified_and_size(path: Path) -> tuple[int, int] | None:
    try:
        status = path.stat()
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size


def _query(database: Path, sql: str) -> list[tuple]:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STATE_DIR, prefix="pages-") as folder:
        unlocked_copy = Path(folder) / "db"
        shutil.copyfile(database, unlocked_copy)
        write_ahead_log = database.with_name(f"{database.name}-wal")
        if write_ahead_log.exists():
            shutil.copyfile(write_ahead_log, Path(folder) / "db-wal")
        connection = sqlite3.connect(unlocked_copy)
        try:
            return connection.execute(sql).fetchall()
        finally:
            connection.close()


def _firefox_profile_names(ini: Path) -> list[str]:
    parser = ConfigParser()
    try:
        parser.read(ini, encoding="utf-8")
    except (OSError, InvalidIni):
        return []

    def listed(section_kind: str, key: str) -> list[str]:
        sections = [parser[name] for name in parser.sections() if name.startswith(section_kind)]
        return [section[key] for section in sections if key in section]

    used_by_an_installation = listed("Install", "Default")
    return used_by_an_installation or listed("Profile", "Path")


def _chrome_bookmarks(path: Path) -> Iterator[tuple[str, str]]:
    try:
        roots = json.loads(path.read_text(encoding="utf-8")).get("roots", {})
    except (OSError, ValueError):
        return
    for root in roots.values():
        if isinstance(root, dict):
            yield from _bookmarks_under(root)


def _bookmarks_under(node: dict[str, Any]) -> Iterator[tuple[str, str]]:
    url = str(node.get("url", ""))
    if node.get("type") == "url" and url.startswith("http"):
        yield url, node.get("name") or ""
    for child in node.get("children") or []:
        yield from _bookmarks_under(child)
