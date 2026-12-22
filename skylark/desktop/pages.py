import logging
import math
import re
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from itertools import islice
from typing import Any, Self
from urllib.parse import urlsplit

from skylark.desktop.background import in_background
from skylark.desktop.profiles import Page, Profile, every_profile
from skylark.matching import Text, fold, score, words

log = logging.getLogger("skylark.pages")

SECONDS_BETWEEN_READS = 60
POOR_MATCH = 0.6
SHARE_OF_WORDS_IN_A_CANDIDATE = 0.6
SHARE_OF_THE_BEST_SCORE = 0.75
VISITS_OF_A_FAMILIAR_PAGE = 3
MOST_PAGES_OF_ONE_SITE = 3

OWN_ADDRESS_BONUS = 1.0
VISITS_WEIGHT, MOST_VISITS_LOG = 0.05, 6
BOOKMARK_BONUS = 0.15
HOME_PAGE_BONUS = 0.1
RECENT_BONUS, RECENT_SECONDS = 0.1, 30 * 86400

_ONE_TIME_SECRET = re.compile(
    r"[?&#;][^=&#]*(token|code|session|auth|secret|sig|passw|pwd|key|ticket|state)[^=&#]*=", re.IGNORECASE
)

Match = dict[str, Any]


@dataclass(frozen=True, slots=True)
class KnownPage:
    page: Page
    browser: str
    host: str
    is_home_page: bool
    names: Text
    host_words: Text
    everything: Text

    @classmethod
    def of(cls, page: Page, browser: str) -> Self:
        address = urlsplit(page.url)
        host = bare_host(page.url)
        names = f"{page.title} {page.bookmark or ''}"
        return cls(
            page,
            browser,
            host,
            is_home_page=address.path in ("", "/") and not address.query,
            names=Text(names),
            host_words=Text(host),
            everything=Text(f"{names} {host} {address.path}"),
        )

    def updated(self, page: Page) -> Self:
        same_words = (page.title, page.bookmark) == (self.page.title, self.page.bookmark)
        return replace(self, page=page) if same_words else self.of(page, self.browser)

    def likeness(self, query: str, fuzzy: bool) -> float:
        return max(
            score(query, self.names, fuzzy),
            score(query, self.host_words, fuzzy),
            0.95 * score(query, self.everything, fuzzy),
        )


@dataclass(frozen=True)
class _Reading:
    time: float
    state: tuple
    pages: list[KnownPage]


class Pages:
    def __init__(self) -> None:
        self._readings: dict[Profile, _Reading] = {}
        self._lock = threading.Lock()

    def all(self) -> list[KnownPage]:
        pages, outdated = [], []
        with self._lock:
            for profile in every_profile():
                if profile not in self._readings:
                    self._read(profile)
                reading = self._readings[profile]
                if time.monotonic() - reading.time > SECONDS_BETWEEN_READS:
                    outdated.append(profile)
                pages += reading.pages
        if outdated:
            in_background("pages", lambda: self._read_again(outdated))
        return pages

    def knows_host(self, url: str) -> bool:
        host = bare_host(url)
        return any(known.host == host for known in self.all())

    def find(self, query: str, places: dict[str, str], history: bool = True, limit: int = 5) -> list[Match]:
        found = [*_own_addresses(query, places), *(self._visited(query) if history else ())]
        found.sort(key=lambda match: -match["score"])
        best = islice(_without_repeats(found), limit)
        return [{**match, "score": round(match["score"], 2)} for match in best]

    def _visited(self, query: str) -> Iterator[Match]:
        now = time.time()
        for likeness, known in self._matching(query):
            page = known.page
            if page.bookmark is None and _ONE_TIME_SECRET.search(page.url):
                continue
            yield {
                "url": page.url,
                "title": page.title or page.bookmark or known.host,
                "source": _source(known),
                "visits": page.visits,
                "score": likeness + _importance(known, now),
            }

    def _matching(self, query: str) -> list[tuple[float, KnownPage]]:
        beginnings = [word[: max(3, len(word) - 2)] for word in words(query)]
        if not beginnings:
            return []
        pages = self.all()
        enough = SHARE_OF_WORDS_IN_A_CANDIDATE * len(beginnings)
        candidates = [
            known for known in pages if sum(part in known.everything.joined for part in beginnings) >= enough
        ]
        found = _rated(query, candidates, fuzzy=False) or _rated(
            query, filter(_is_familiar, pages), fuzzy=True
        )
        best = max((likeness for likeness, _ in found), default=0)
        return [match for match in found if match[0] >= SHARE_OF_THE_BEST_SCORE * best]

    def _read_again(self, profiles: list[Profile]) -> None:
        for profile in profiles:
            self._read(profile)

    def _read(self, profile: Profile) -> None:
        started = time.monotonic()
        state = profile.state()
        earlier = self._readings.get(profile, _Reading(0.0, (), []))
        pages = earlier.pages
        if state != earlier.state:
            try:
                pages = _known(profile, pages)
                spent = time.monotonic() - started
                log.info(
                    "%s: %d pages (%s) in %.2f s", profile.browser, len(pages), profile.folder.name, spent
                )
            except (OSError, sqlite3.Error) as error:
                log.warning("%s history, keeping the earlier one: %s", profile.browser, error)
        self._readings[profile] = _Reading(started, state, pages)


def bare_host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _known(profile: Profile, earlier: list[KnownPage]) -> list[KnownPage]:
    by_url = {known.page.url: known for known in earlier}
    return [
        by_url[page.url].updated(page) if page.url in by_url else KnownPage.of(page, profile.browser)
        for page in profile.pages()
    ]


def _rated(query: str, pages: Iterable[KnownPage], fuzzy: bool) -> list[tuple[float, KnownPage]]:
    rated = ((known.likeness(query, fuzzy), known) for known in pages)
    return [match for match in rated if match[0] >= POOR_MATCH]


def _is_familiar(known: KnownPage) -> bool:
    return known.page.visits >= VISITS_OF_A_FAMILIAR_PAGE or known.page.bookmark is not None


def _own_addresses(query: str, places: dict[str, str]) -> Iterator[Match]:
    for name, url in places.items():
        likeness = score(query, name)
        if likeness >= POOR_MATCH:
            yield {
                "url": url,
                "title": name,
                "source": "own addresses",
                "score": likeness + OWN_ADDRESS_BONUS,
            }


def _importance(known: KnownPage, now: float) -> float:
    age = max(0.0, now - known.page.last_visit)
    return (
        VISITS_WEIGHT * min(math.log1p(known.page.visits), MOST_VISITS_LOG)
        + BOOKMARK_BONUS * (known.page.bookmark is not None)
        + HOME_PAGE_BONUS * known.is_home_page
        + RECENT_BONUS * math.exp(-age / RECENT_SECONDS)
    )


def _source(known: KnownPage) -> str:
    kind = "history" if known.page.bookmark is None else f"bookmark “{known.page.bookmark}”"
    return f"{kind}, {known.browser}"


def _without_repeats(matches: list[Match]) -> Iterator[Match]:
    seen: set[tuple] = set()
    of_the_site: Counter[str] = Counter()
    for match in matches:
        address = urlsplit(match["url"])
        site = address.hostname or ""
        same_title = (site, fold(match["title"]))
        same_address = (site, address.path.rstrip("/"), address.query)
        if {same_title, same_address} & seen or of_the_site[site] >= MOST_PAGES_OF_ONE_SITE:
            continue
        seen |= {same_title, same_address}
        of_the_site[site] += 1
        yield match
