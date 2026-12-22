import os
import shutil
import tomllib
from collections.abc import Iterator

from skylark import languages
from skylark.client import send
from skylark.config import Config
from skylark.i18n import tr
from skylark.input import layout, solaar
from skylark.setup import packages
from skylark.setup.check import Check, judge, output_of

_INSTALL_SYSTEM = "skylark install --system"


def session(_config: Config) -> Iterator[Check]:
    kwin_on_wayland = bool(output_of("pgrep", "-x", "kwin_wayland"))
    kde = "KDE" in os.environ.get("XDG_CURRENT_DESKTOP", "")
    wayland = os.environ.get("XDG_SESSION_TYPE") == "wayland" or bool(os.environ.get("WAYLAND_DISPLAY"))
    yield judge(
        "core",
        tr("KDE Plasma on Wayland"),
        kwin_on_wayland or (kde and wayland),
        problem=tr("Windows, screenshots and overlays work only in KWin on Wayland."),
    )


def system_packages(_config: Config) -> Iterator[Check]:
    title = tr("System packages")
    if not shutil.which("rpm"):
        names = ", ".join(packages.FEDORA)
        detail = tr("Not Fedora: check for the counterparts of {names} yourself.", names=names)
        yield Check("core", title, "warn", detail)
        return
    missing = packages.missing()
    problem = tr("Missing: {names}", names=", ".join(missing))
    yield judge("core", title, not missing, problem=problem, fix=_INSTALL_SYSTEM)


def typing(config: Config) -> Iterator[Check]:
    yield judge(
        "core",
        tr("Typing and clicking (/dev/uinput)"),
        os.access("/dev/uinput", os.W_OK),
        problem=tr("Without access no text can be typed."),
        fix=_INSTALL_SYSTEM,
    )
    name, variant = layout.current()
    writable = layout.keys(name, variant) or layout.keys("us")
    missing = [letter for letter in _letters(config.user_language) if letter not in writable]
    yield judge(
        "core",
        tr("Keyboard layout"),
        not missing,
        detail=name,
        problem=tr(
            "The layout “{layout}” has no {letters}: these come out without their accents, or not at all.",
            layout=name,
            letters=" ".join(missing),
        ),
        fix=tr("System Settings → Keyboard → Layouts: add a layout of your language and put it first"),
        otherwise="warn",
    )


def triggers(config: Config) -> Iterator[Check]:
    title = tr("How to start talking")
    shortcuts = [config.shortcut_dictate, config.shortcut_new, config.shortcut_continue]
    button = solaar.button()
    known = [f"{button} (Solaar)" if button else "", *shortcuts]
    yield judge(
        "core",
        title,
        any(known),
        detail=" · ".join(filter(None, known)),
        problem=tr("No shortcut is set."),
        fix="skylark set shortcut_dictate 'Meta+Alt+Space'",
    )
    if button:
        yield from _mouse_button(config)


def service(_config: Config) -> Iterator[Check]:
    status = send({"cmd": "status"})
    yield judge(
        "core",
        tr("The service is running"),
        bool(status),
        detail=(status or {}).get("headline", ""),
        fix="systemctl --user restart skylark",
    )
    if status:
        yield from _shortcuts(status.get("shortcut_errors") or {})


def _letters(language: str) -> str:
    letters = tomllib.loads((languages.ROOT / "letters.toml").read_text(encoding="utf-8"))
    return letters.get(language, "")


def _mouse_button(config: Config) -> Iterator[Check]:
    if not solaar.running():
        problem = tr("Solaar is not running, so the button does nothing.")
        yield Check("core", tr("Mouse button"), "warn", problem, "solaar --window=hide")
    has_own_shortcuts = config.shortcut_new and config.shortcut_continue
    if config.assistant_enabled and not has_own_shortcuts:
        from skylark.input import modifiers

        yield judge(
            "assistant",
            tr("Ctrl and Shift with the mouse button"),
            modifiers.readable(),
            problem=tr(
                "The keyboard cannot be read, so Ctrl and Shift do not change what the mouse button does. "
                "Give the assistant shortcuts of its own, "
                "or allow reading the keyboard (every program of yours can then read the keys)."
            ),
            fix="skylark set shortcut_new 'Meta+Alt+N'; skylark set shortcut_continue 'Meta+Alt+M'",
            otherwise="warn",
        )


def _shortcuts(errors: dict[str, str]) -> Iterator[Check]:
    if not errors:
        return
    from skylark.input.shortcuts import ACTIONS

    for action, reason in errors.items():
        title = tr("Shortcut: {name}", name=tr(ACTIONS.get(action, action)))
        yield Check("core", title, "fail", reason, tr("skylark settings → Dictation: pick another"))
