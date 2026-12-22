import functools
import os
import shutil
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from skylark.desktop.applications import outside_this_service
from skylark.i18n import tr

HOME = Path.home()
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config")
FLATPAKS = HOME / ".var/app"
SNAPS = HOME / "snap"
EXTRA_COMMAND_FOLDERS = (
    "/var/lib/flatpak/exports/bin",
    str(HOME / ".local/share/flatpak/exports/bin"),
    "/snap/bin",
)
CHOSEN_BY_THE_DESKTOP = "auto"


class Family(StrEnum):
    FIREFOX = "firefox"
    CHROME = "chrome"


@dataclass(frozen=True)
class Browser:
    name: str
    label: str
    family: Family
    commands: tuple[str, ...]
    desktop_ids: tuple[str, ...]
    profile_roots: tuple[Path, ...]

    @property
    def command(self) -> str | None:
        path = os.pathsep.join([os.environ.get("PATH", ""), *EXTRA_COMMAND_FOLDERS])
        return next((found for name in self.commands if (found := shutil.which(name, path=path))), None)


def _chrome(
    name: str, label: str, *, commands: tuple[str, ...], desktop_id: str, folder: str, flatpak: str
) -> Browser:
    return Browser(
        name,
        label,
        Family.CHROME,
        commands=(*commands, flatpak),
        desktop_ids=(desktop_id, flatpak),
        profile_roots=(
            CONFIG / folder,
            FLATPAKS / flatpak / "config" / folder,
            SNAPS / name / "common" / name,
        ),
    )


BROWSERS = (
    Browser(
        "firefox",
        "Firefox",
        Family.FIREFOX,
        commands=("firefox", "firefox-esr", "org.mozilla.firefox"),
        desktop_ids=("firefox", "firefox-esr", "org.mozilla.firefox", "firefox_firefox"),
        profile_roots=(
            CONFIG / "mozilla/firefox",
            HOME / ".mozilla/firefox",
            SNAPS / "firefox/common/.mozilla/firefox",
            FLATPAKS / "org.mozilla.firefox/.mozilla/firefox",
            FLATPAKS / "org.mozilla.firefox/config/mozilla/firefox",
        ),
    ),
    _chrome(
        "chrome",
        "Chrome",
        commands=("google-chrome-stable", "google-chrome"),
        desktop_id="google-chrome",
        folder="google-chrome",
        flatpak="com.google.Chrome",
    ),
    _chrome(
        "chromium",
        "Chromium",
        commands=("chromium", "chromium-browser"),
        desktop_id="chromium-browser",
        folder="chromium",
        flatpak="org.chromium.Chromium",
    ),
    _chrome(
        "brave",
        "Brave",
        commands=("brave-browser", "brave"),
        desktop_id="brave-browser",
        folder="BraveSoftware/Brave-Browser",
        flatpak="com.brave.Browser",
    ),
    _chrome(
        "vivaldi",
        "Vivaldi",
        commands=("vivaldi-stable", "vivaldi"),
        desktop_id="vivaldi-stable",
        folder="vivaldi",
        flatpak="com.vivaldi.Vivaldi",
    ),
    _chrome(
        "edge",
        "Edge",
        commands=("microsoft-edge-stable", "microsoft-edge"),
        desktop_id="microsoft-edge",
        folder="microsoft-edge",
        flatpak="com.microsoft.Edge",
    ),
)


@functools.cache
def default_browser() -> Browser | None:
    try:
        answer = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=5
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    desktop_id = answer.strip().removesuffix(".desktop").lower()
    return next((browser for browser in BROWSERS if desktop_id in map(str.lower, browser.desktop_ids)), None)


def pick(name: str) -> Browser | None:
    if not name or name == CHOSEN_BY_THE_DESKTOP:
        browser = default_browser()
        return browser if browser and browser.command else None
    browser = _by_name(name)
    if browser is None:
        known = ", ".join(browser.name for browser in BROWSERS)
        raise ValueError(tr("unknown browser {name}: known are {names}", name=name, names=known))
    if browser.command is None:
        raise ValueError(tr("{name} is not installed", name=browser.label))
    return browser


def open_url(url: str, browser: Browser | None) -> str:
    command = [*_new_tab(browser), url]
    if shutil.which("systemd-run"):
        command = [*outside_this_service(), *command]
    subprocess.run(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    return browser.label if browser else "default browser"


def _new_tab(browser: Browser | None) -> list[str]:
    if browser is None or browser.command is None:
        return ["xdg-open"]
    return [browser.command, "--new-tab"] if browser.family is Family.FIREFOX else [browser.command]


def _by_name(name: str) -> Browser | None:
    wanted = name.strip().lower()
    return next((browser for browser in BROWSERS if wanted in (browser.name, browser.label.lower())), None)
