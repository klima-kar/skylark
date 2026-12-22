import re
from collections.abc import Iterable, Mapping
from enum import StrEnum
from typing import Any

from skylark import languages
from skylark.matching import fold


class Risk(StrEnum):
    SENDING = "sending"
    PUBLISHING = "publishing"
    PURCHASE = "a purchase"
    DELETING = "deleting"
    SYSTEM = "changing the system"
    ACCOUNT = "the account"
    DELETING_FOR_GOOD = "deleting for good"
    CLEARING_DATA = "clearing data"
    LOGGING_OUT = "logging out"


LONGEST_BUTTON_NAME_WORDS = 6
CHATS = (
    "discord",
    "slack",
    "telegram",
    "signal",
    "whatsapp",
    "messenger",
    "teams",
    "element",
    "mattermost",
    "ferdium",
    "thunderbird",
    "zapzap",
    "vesktop",
    "beeper",
    "google chat",
    "instagram",
    "gajim",
    "neochat",
)
TERMINALS = (
    "konsole",
    "yakuake",
    "kitty",
    "alacritty",
    "wezterm",
    "ghostty",
    "gnome-terminal",
    "ptyxis",
    "xterm",
    "foot",
)
RISKY_COMBOS = {
    "ctrl+enter": Risk.SENDING,
    "ctrl+return": Risk.SENDING,
    "shift+delete": Risk.DELETING_FOR_GOOD,
    "shift+del": Risk.DELETING_FOR_GOOD,
    "ctrl+shift+delete": Risk.CLEARING_DATA,
    "ctrl+alt+delete": Risk.LOGGING_OUT,
}
_RISKY_COMMANDS = (
    r"\b(rm|rmdir|shred|unlink|truncate|dd|mkfs\S*|fdisk|parted|wipefs)\b",
    r"\b(sudo|pkexec|doas|su|kill|killall|pkill|reboot|poweroff|shutdown|halt|chown|chmod|userdel|crontab)\b",
    r"\b(dnf|apt|apt-get|flatpak|pip|npm|cargo|brew)\s+(\S+\s+)*?"
    r"(install|remove|uninstall|upgrade|update|autoremove|publish)",
    r"\bgit\s+(push|reset|clean|rebase|checkout\s+--|branch\s+-D|merge)",
    r"\bgh\s+\S+\s+(create|merge|close|delete|comment)",
    r"\b(docker|podman|kubectl|systemctl|virsh)\s+(\S+\s+)*?"
    r"(rm|rmi|prune|delete|stop|restart|down|kill|apply|disable)",
    r"\b(curl|wget)\b.*\|\s*(ba)?sh",
    r">\s*/dev/sd",
    r"\bfind\b.*-delete",
)


def risky_name(name: str) -> Risk | None:
    label = _LEADING_COUNT.sub("", fold(name)).strip(" .…>»→!*✕×")
    if not label or len(label.split()) > LONGEST_BUTTON_NAME_WORDS or _HARMLESS_BUTTON.match(label):
        return None
    return next((risk for risk, beginning in _RISKY_BEGINNINGS.items() if beginning.match(label)), None)


def named_by_user(said: str, name: str) -> bool:
    command, button = _plain(said), _plain(name)
    if not button:
        return False
    asked_to_click = re.search(rf"\b(?:{_CLICK_VERBS})(?: \w+){{0,3}}? {button}\b", command)
    return bool(asked_to_click) and not re.search(rf"\b(?:{_NOT_YET})\b", command)


def risky_shell(command: str) -> bool:
    return bool(_RISKY_SHELL.search(command))


def risky_combo(combo: str) -> Risk | None:
    return RISKY_COMBOS.get(combo.lower().replace(" ", ""))


def is_chat(window: Mapping[str, Any] | None) -> bool:
    if not window:
        return False
    return bool(_CHAT.search(fold(f"{window.get('app', '')} {window.get('title', '')}")))


def is_terminal(window: Mapping[str, Any] | None) -> bool:
    app = fold((window or {}).get("app", ""))
    return any(terminal in app for terminal in TERMINALS)


def _plain(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text)))


def _one_of(texts: Iterable[str]) -> str:
    return "|".join(re.escape(text) for text in texts)


def _beginning(name: str) -> str:
    any_ending = name.endswith("*")
    return re.escape(fold(name.rstrip("*"))) + ("" if any_ending else r"(?!\w)")


def _risky_beginnings() -> dict[Risk, re.Pattern[str]]:
    names: dict[Risk, list[str]] = {}
    for risk in Risk:
        for words in _WORDS:
            names.setdefault(risk, []).extend(words["risky_buttons"].get(risk.name.lower(), []))
    return {risk: re.compile("|".join(map(_beginning, listed))) for risk, listed in names.items() if listed}


def _harmless_buttons() -> re.Pattern[str]:
    buttons = [words["harmless_buttons"] for words in _WORDS if "harmless_buttons" in words]
    return re.compile("|".join(map(_harmless_in_one_language, buttons)))


def _harmless_in_one_language(buttons: Mapping[str, Any]) -> str:
    things, only_shown = _one_of(buttons["things"]), _one_of(buttons["only_shown"])
    return rf"(?:{things})(?:{buttons['plural_ending']})? (?:{only_shown})\b"


def _clicking(key: str) -> str:
    return _one_of(_plain(word) for words in _WORDS for word in words["clicking"][key])


_WORDS = [words for words in languages.every("safety").values() if words]
_LEADING_COUNT = re.compile(r"^\W*\d+\W+")
_RISKY_BEGINNINGS = _risky_beginnings()
_HARMLESS_BUTTON = _harmless_buttons()
_CLICK_VERBS = _clicking("verbs")
_NOT_YET = _clicking("not_yet")
_RISKY_SHELL = re.compile("|".join(_RISKY_COMMANDS), re.IGNORECASE)
_CHAT = re.compile(rf"\b(?:{_one_of(CHATS)})")
