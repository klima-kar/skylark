import os
import shutil
import subprocess
from collections.abc import Iterator
from configparser import ConfigParser, SectionProxy
from configparser import Error as InvalidIni
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Self

from skylark import languages
from skylark.matching import Text, score

POOR_MATCH = 0.6
SHORTER_NAME_BONUS = 0.002
LONGEST_COMPARED_NAME = 50


@dataclass(frozen=True)
class App:
    id: str
    name: str
    names: str
    keywords: str
    wm_class: str


@dataclass(frozen=True, slots=True)
class _Searchable:
    app: App
    names: Text
    id: Text
    keywords: Text

    @classmethod
    def of(cls, app: App) -> Self:
        return cls(app, Text(app.names), Text(app.id), Text(app.keywords))


_Version = tuple[int, int, int, int]
_Remembered = dict[tuple[str, Path, _Version], _Searchable | None]

_remembered: dict[tuple[str, ...], _Remembered] = {}


def find_apps(query: str, *codes: str) -> list[tuple[float, App]]:
    rated = [(_likeness(query, each), each.app) for each in _installed(codes)]
    good = [
        (rating - SHORTER_NAME_BONUS * min(len(app.name), LONGEST_COMPARED_NAME), app)
        for rating, app in rated
        if rating >= POOR_MATCH
    ]
    return sorted(good, key=lambda match: -match[0])


@cache
def names_of(app_id: str) -> str:
    codes = tuple(languages.available())
    entries = (_entry(folder / f"{app_id}.desktop") for folder in _folders())
    entry = next(filter(None, entries), None)
    return _app(app_id, entry, codes).names if entry else ""


def start(app_id: str) -> None:
    if shutil.which("kstart"):
        command = ["kstart", "--application", app_id]
    else:
        command = [*outside_this_service(), "gtk-launch", app_id]
    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def outside_this_service() -> list[str]:
    return ["systemd-run", "--user", "--collect", "--quiet", "--slice=app.slice", "--"]


def _likeness(query: str, known: _Searchable) -> float:
    return max(score(query, known.names), 0.95 * score(query, known.id), 0.7 * score(query, known.keywords))


def _installed(codes: tuple[str, ...]) -> list[_Searchable]:
    before, now = _remembered.get(codes, {}), {}
    found: dict[str, _Searchable | None] = {}
    for app_id, path in _desktop_files():
        if app_id in found or (version := _version(path)) is None:
            continue
        key = (app_id, path, version)
        if key in before:
            now[key] = before[key]
        elif (entry := _entry(path)) is not None:
            now[key] = _Searchable.of(_app(app_id, entry, codes)) if _in_menus(entry) else None
        else:
            continue
        found[app_id] = now[key]
    _remembered[codes] = now
    return [known for known in found.values() if known]


def _version(path: Path) -> _Version | None:
    try:
        status = path.stat()
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size, status.st_ino, status.st_ctime_ns


def _desktop_files() -> Iterator[tuple[str, Path]]:
    for folder in _folders():
        for path in sorted(folder.glob("**/*.desktop")):
            yield "-".join(path.relative_to(folder).parts).removesuffix(".desktop"), path


def _folders() -> list[Path]:
    own = os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))
    system = os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")
    flatpaks = [f"{own}/flatpak/exports/share", "/var/lib/flatpak/exports/share"]
    return [Path(folder) / "applications" for folder in dict.fromkeys([own, *system, *flatpaks]) if folder]


def _entry(path: Path) -> SectionProxy | None:
    parser = ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(path.read_text(encoding="utf-8", errors="replace"))
        return parser["Desktop Entry"]
    except (OSError, InvalidIni, KeyError):
        return None


def _in_menus(entry: SectionProxy) -> bool:
    switched_off = "true" in (entry.get("NoDisplay", "").lower(), entry.get("Hidden", "").lower())
    return entry.get("Type") == "Application" and not switched_off


def _app(app_id: str, entry: SectionProxy, codes: tuple[str, ...]) -> App:
    names = _translations(entry, "Name", codes)
    keywords = _translations(entry, "GenericName", codes) + _translations(entry, "Keywords", codes)
    shown = next((entry[key] for code in reversed(codes) if (key := f"Name[{code}]") in entry), None)
    return App(
        id=app_id,
        name=entry.get("Name", app_id) if shown is None else shown,
        names=" ".join(names or [app_id]),
        keywords=" ".join(keywords),
        wm_class=entry.get("StartupWMClass", ""),
    )


def _translations(entry: SectionProxy, key: str, codes: tuple[str, ...]) -> list[str]:
    texts = [entry.get(key), *(entry.get(f"{key}[{code}]") for code in codes)]
    return list(dict.fromkeys(text for text in texts if text))
