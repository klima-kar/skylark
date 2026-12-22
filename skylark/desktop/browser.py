"""The user's web browser: opening pages, and finding "my Home Assistant" by name.

- Firefox and Chrome families, installed as packages, flatpaks or snaps. ``browser = "auto"`` in
  config.toml takes the desktop's default browser.
- ``Pages.find`` looks up the user's own ``[places]``, then bookmarks and history of every
  browser found, so the assistant never has to guess an address. Read only, from a copy
  (a running browser locks its files); nothing leaves this computer except the few matches
  the assistant asked for.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from configparser import ConfigParser, Error as IniError
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from skylark.paths import STATE_DIR
from skylark.i18n import tr
from skylark.matching import Text, fold, score, words

log = logging.getLogger("skylark.browser")

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
FLATPAK = HOME / ".var/app"
EXTRA_PATH = ("/var/lib/flatpak/exports/bin", str(HOME / ".local/share/flatpak/exports/bin"), "/snap/bin")
RECHECK_S = 60  # a running browser writes all the time: re-read its files at most this often
# WHY: sign-in redirects carry one-time codes and tokens; useless to open and not for a model's eyes.
SECRET = re.compile(r"[?&#;][^=&#]*(token|code|session|auth|secret|sig|passw|pwd|key|ticket|state)[^=&#]*=", re.I)


@dataclass(frozen=True)
class Browser:
    name: str  # as in config.toml
    label: str
    kind: str  # "firefox" | "chrome": the profile format and the command line
    commands: tuple[str, ...]
    desktop_ids: tuple[str, ...]
    roots: tuple[Path, ...]  # where the profiles live

    @property
    def command(self) -> str | None:
        path = os.pathsep.join([os.environ.get("PATH", ""), *EXTRA_PATH])
        return next((c for c in (shutil.which(n, path=path) for n in self.commands) if c), None)


def _chrome(name: str, label: str, commands: tuple[str, ...], desktop: str, folder: str, flatpak: str) -> Browser:
    return Browser(name, label, "chrome", (*commands, flatpak), (desktop, flatpak),
                   (CONFIG / folder, FLATPAK / flatpak / "config" / folder, HOME / "snap" / name / "common" / name))


BROWSERS = (
    Browser("firefox", "Firefox", "firefox", ("firefox", "firefox-esr", "org.mozilla.firefox"),
            ("firefox", "firefox-esr", "org.mozilla.firefox", "firefox_firefox"),
            (CONFIG / "mozilla/firefox", HOME / ".mozilla/firefox", HOME / "snap/firefox/common/.mozilla/firefox",
             FLATPAK / "org.mozilla.firefox/.mozilla/firefox", FLATPAK / "org.mozilla.firefox/config/mozilla/firefox")),
    _chrome("chrome", "Chrome", ("google-chrome-stable", "google-chrome"), "google-chrome",
            "google-chrome", "com.google.Chrome"),
    _chrome("chromium", "Chromium", ("chromium", "chromium-browser"), "chromium-browser",
            "chromium", "org.chromium.Chromium"),
    _chrome("brave", "Brave", ("brave-browser", "brave"), "brave-browser",
            "BraveSoftware/Brave-Browser", "com.brave.Browser"),
    _chrome("vivaldi", "Vivaldi", ("vivaldi-stable", "vivaldi"), "vivaldi-stable", "vivaldi", "com.vivaldi.Vivaldi"),
    _chrome("edge", "Edge", ("microsoft-edge-stable", "microsoft-edge"), "microsoft-edge",
            "microsoft-edge", "com.microsoft.Edge"),
)
NAMES = tuple(b.name for b in BROWSERS)


def by_name(name: str) -> Browser | None:
    return next((b for b in BROWSERS if name.strip().lower() in (b.name, b.label.lower())), None)


_default: Browser | None | bool = False


def default_browser() -> Browser | None:
    """The desktop's default browser, if it is one we know (asked once: xdg-settings takes ~50 ms)."""
    global _default
    if _default is False:
        try:
            out = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True,
                                 text=True, timeout=5).stdout.strip().removesuffix(".desktop").lower()
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        _default = next((b for b in BROWSERS if out in (d.lower() for d in b.desktop_ids)), None)
    return _default or None


def pick(name: str) -> Browser | None:
    """The browser to use: the named one, else the default ("auto"). None = leave it to xdg-open."""
    if name and name != "auto":
        b = by_name(name)
        if b is None:
            raise ValueError(tr("unknown browser {name}: known are {names}", name=name, names=', '.join(NAMES)))
        if b.command is None:
            raise ValueError(tr("{name} is not installed", name=b.label))
        return b
    b = default_browser()
    return b if b and b.command else None


def open_url(url: str, browser: Browser | None) -> str:
    """Open ``url`` in a new tab; returns the browser's label."""
    if browser is None:
        cmd, label = ["xdg-open", url], "default browser"
    else:
        cmd = [browser.command, *(["--new-tab"] if browser.kind == "firefox" else []), url]
        label = browser.label
    # WHY systemd-run: if this starts the browser, it must not live (and die) in our service.
    if shutil.which("systemd-run"):
        cmd = ["systemd-run", "--user", "--collect", "--quiet", "--slice=app.slice", "--", *cmd]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    return label


# ---- looking pages up ---------------------------------------------------------------------


@dataclass
class Page:
    url: str
    title: str
    visits: int = 0
    last: float = 0.0  # unix time of the last visit
    bookmark: str | None = None  # its name in the bookmarks
    browser: str = ""

    def prepare(self) -> None:
        """Split its texts into words once: doing it per search took seconds over a whole history."""
        parts = urlsplit(self.url)
        self.host = (parts.hostname or "").removeprefix("www.")
        self.root = parts.path in ("", "/") and not parts.query
        self.names_t = Text(f"{self.title} {self.bookmark or ''}")
        self.host_t = Text(self.host)
        self.all_t = Text(f"{self.title} {self.bookmark or ''} {self.host} {parts.path}")


def _query(db: Path, sql: str) -> list[tuple]:
    """Run ``sql`` on a private copy of a browser's database (with its write-ahead log)."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=STATE_DIR, prefix="pages-") as tmp:
        copy = Path(tmp) / "db"
        shutil.copyfile(db, copy)
        wal = db.with_name(db.name + "-wal")
        if wal.exists():
            shutil.copyfile(wal, Path(tmp) / "db-wal")
        con = sqlite3.connect(copy)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()


def _firefox_profiles(root: Path) -> list[Path]:
    ini = ConfigParser()
    try:
        ini.read(root / "profiles.ini", encoding="utf-8")
    except (OSError, IniError):
        return []
    # An [Install…] section names the profile that installation really uses.
    used = [ini[s]["Default"] for s in ini.sections() if s.startswith("Install") and "Default" in ini[s]]
    if not used:
        used = [ini[s]["Path"] for s in ini.sections() if s.startswith("Profile") and "Path" in ini[s]]
    paths = [p if (p := Path(u)).is_absolute() else root / u for u in used]
    return [p for p in paths if (p / "places.sqlite").exists()]


def _chrome_profiles(root: Path) -> list[Path]:
    return [p for p in sorted(root.glob("*")) if (p.name == "Default" or p.name.startswith("Profile "))
            and ((p / "History").exists() or (p / "Bookmarks").exists())]


def _read_firefox(profile: Path) -> list[Page]:
    rows = _query(profile / "places.sqlite", """
        SELECT p.url, p.title, p.visit_count, p.last_visit_date / 1e6,
               (SELECT coalesce(b.title, '') FROM moz_bookmarks b WHERE b.fk = p.id AND b.type = 1 LIMIT 1)
        FROM moz_places p WHERE p.url LIKE 'http%' AND (p.visit_count > 0 OR p.foreign_count > 0)""")
    return [Page(u, t or "", v or 0, last or 0.0, mark) for u, t, v, last, mark in rows]


def _read_chrome(profile: Path) -> list[Page]:
    pages: dict[str, Page] = {}
    if (profile / "History").exists():
        for u, t, v, last in _query(profile / "History", """
                SELECT url, title, visit_count, last_visit_time / 1e6 - 11644473600
                FROM urls WHERE hidden = 0 AND url LIKE 'http%'"""):
            pages[u] = Page(u, t or "", v or 0, max(0.0, last or 0.0))

    def walk(node: dict) -> None:
        if node.get("type") == "url" and str(node.get("url", "")).startswith("http"):
            page = pages.setdefault(node["url"], Page(node["url"], ""))
            page.bookmark = node.get("name") or ""
        for child in node.get("children") or []:
            walk(child)

    try:
        for top in json.loads((profile / "Bookmarks").read_text(encoding="utf-8")).get("roots", {}).values():
            if isinstance(top, dict):
                walk(top)
    except (OSError, ValueError):
        pass
    return list(pages.values())


class Pages:
    """Bookmarks and history of the installed browsers, kept in memory once read."""

    def __init__(self) -> None:
        self._cache: dict[Path, tuple[float, tuple, list[Page]]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _signature(profile: Path) -> tuple:
        out = []
        for name in ("places.sqlite", "places.sqlite-wal", "History", "Bookmarks"):
            try:
                st = (profile / name).stat()
                out.append((st.st_mtime_ns, st.st_size))
            except OSError:
                out.append(None)
        return tuple(out)

    def all(self) -> list[Page]:
        """Every known page. Stale lists are returned as they are and re-read in the background."""
        pages, stale = [], []
        with self._lock:
            for b in BROWSERS:
                find, read = ((_firefox_profiles, _read_firefox) if b.kind == "firefox"
                              else (_chrome_profiles, _read_chrome))
                for profile in (p for root in b.roots for p in find(root)):
                    if profile not in self._cache:
                        self._load(b, profile, read)
                    elif time.monotonic() - self._cache[profile][0] > RECHECK_S:
                        stale.append((b, profile, read))
                    pages += self._cache[profile][2]
        if stale:
            threading.Thread(target=self._refresh, args=(stale,), daemon=True, name="pages").start()
        return pages

    def _refresh(self, stale: list[tuple]) -> None:
        for args in stale:
            self._load(*args)

    def _load(self, b: Browser, profile: Path, read) -> None:
        _, sig, pages = self._cache.get(profile, (0.0, (), []))
        t0, new = time.monotonic(), self._signature(profile)
        if new != sig:
            try:
                fresh, old = read(profile), {p.url: p for p in pages}
                for p in fresh:
                    p.browser = b.label
                    o = old.get(p.url)
                    if o and (o.title, o.bookmark) == (p.title, p.bookmark):
                        o.visits, o.last = p.visits, p.last
                    else:
                        p.prepare()
                        old[p.url] = p
                pages = [old[p.url] for p in fresh]
                log.info("%s: %d pages (%s) in %.2f s", b.label, len(pages), profile.name, time.monotonic() - t0)
            except (OSError, sqlite3.Error) as ex:  # WHY: copied mid-write now and then: keep the old list
                log.warning("%s history: %s", b.label, ex)
        self._cache[profile] = (t0, new, pages)

    def knows_host(self, url: str) -> bool:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        return any(p.host == host for p in self.all())

    @staticmethod
    def _scored(query: str, pages: list[Page], fuzzy: bool) -> list[tuple[float, Page]]:
        out = []
        for p in pages:
            s = max(score(query, p.names_t, fuzzy), score(query, p.host_t, fuzzy),
                    0.95 * score(query, p.all_t, fuzzy))
            if s >= 0.6:
                out.append((s, p))
        return out

    def _matching(self, query: str) -> list[tuple[float, Page]]:
        # Almost every page fails on this cheap test: does it contain most of the words' beginnings?
        stems = [w[: max(3, len(w) - 2)] for w in words(query)]
        if not stems:
            return []
        pages = self.all()
        near = [p for p in pages if sum(s in p.all_t.joined for s in stems) >= 0.6 * len(stems)]
        out = self._scored(query, near, False)
        if not out:  # a misheard name: compare word by word, but only with pages that matter
            out = self._scored(query, [p for p in pages if p.visits >= 3 or p.bookmark is not None], True)
        best = max((s for s, _ in out), default=0)
        return [(s, p) for s, p in out if s >= 0.75 * best]  # no far-fetched ones next to a good match

    def find(self, query: str, places: dict[str, str], history: bool = True, limit: int = 5) -> list[dict]:
        """The best matches for a spoken name, best first: {url, title, source, score}."""
        found: list[tuple[float, dict]] = []
        for name, url in places.items():
            s = score(query, name)
            if s >= 0.6:
                found.append((s + 1.0, {"url": url, "title": name, "source": "own addresses"}))
        now = time.time()
        for s, p in self._matching(query) if history else []:
            if SECRET.search(p.url) and p.bookmark is None:
                continue
            s += 0.05 * min(math.log1p(p.visits), 6)
            s += 0.15 if p.bookmark is not None else 0
            s += 0.1 if p.root else 0
            s += 0.1 * math.exp(-max(0.0, now - p.last) / (30 * 86400))
            source = (f"bookmark “{p.bookmark}”" if p.bookmark is not None else "history") + f", {p.browser}"
            found.append((s, {"url": p.url, "title": p.title or p.bookmark or p.host, "source": source,
                              "visits": p.visits}))
        found.sort(key=lambda f: -f[0])
        out: list[dict] = []
        seen: set = set()
        hosts: dict[str, int] = {}
        for s, item in found:
            parts = urlsplit(item["url"])
            key = (parts.hostname, fold(item["title"]))
            address = (parts.hostname, parts.path.rstrip("/"), parts.query)
            if key in seen or address in seen or hosts.get(parts.hostname or "", 0) >= 3:
                continue
            seen |= {key, address}
            hosts[parts.hostname or ""] = hosts.get(parts.hostname or "", 0) + 1
            out.append({**item, "score": round(s, 2)})
            if len(out) >= limit:
                break
        return out
