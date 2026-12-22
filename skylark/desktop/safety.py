"""What must not happen without the user's yes, decided in code and not by the model.

The daemon asks before a click on a control whose name says it sends, buys, publishes or deletes,
before Enter in a chat window, before a dangerous command typed into a terminal, and before the
shortcuts that send or delete for good. The model cannot answer the question itself: while it is
open its mouse and keyboard are refused (daemon.py).

These are rules of thumb over names. They catch the usual cases, not every one: a picture button
without a name says nothing, so the assistant's instructions ask it to confirm as well.
"""

from __future__ import annotations

import re

from skylark.matching import fold

# How the names of risky controls begin, without diacritics: a whole word, or with * any ending.
# Polish and English.
_RISKY = {
    "sending": "wyslij wysylam wysylaj odpowiedz przeslij zatwierdz* zloz_zamowienie send submit reply reply_all",
    "publishing": "opublik* publikuj udostepnij skomentuj dodaj_komentarz dodaj_wpis dodaj_post tweet publish share post "
                  "comment",
    "a purchase": "kup kupuje kup_teraz zaplac* place_order place_bid place zamawiam zamow finalizuj* subskrybuj wykup "
             "przelej wykonaj_przelew licytuj buy pay order order_now purchase checkout check_out subscribe donate transfer",
    "deleting": "usun skasuj kasuj wyczysc oproznij* odinstaluj* sformatuj delete remove erase uninstall format wipe "
                 "empty_trash discard* odrzuc_zmiany nie_zapisuj don't_save",
    "changing the system": "uruchom_ponownie wylacz_komputer zamknij_system zaktualizuj* zainstaluj* restart reboot shut_down "
                      "power_off update install upgrade merge confirm_merge deploy force_push",
    "the account": "wyloguj* anuluj_subskrypcje zamknij_konto log_out sign_out revoke* deactivate*",
}
_STARTS = [(kind, re.compile("|".join(
    re.escape(w.rstrip("*").replace("_", " ")) + ("" if w.endswith("*") else r"(?!\w)") for w in names.split())))
    for kind, names in _RISKY.items()]
# The same beginnings in names that only show something.
_HARMLESS = re.compile(r"(order|place|format|update|payment|transfer|share|post|comment)s? "
                       r"(history|by|status|details|options|methods|settings|painter|log)\b")
_COUNTED = re.compile(r"^\W*\d+\W+")

CHATS = ("discord", "slack", "telegram", "signal", "whatsapp", "messenger", "teams", "element", "mattermost", "ferdium",
         "thunderbird", "zapzap", "vesktop", "beeper", "google chat", "instagram", "gajim", "neochat")
TERMINALS = ("konsole", "yakuake", "kitty", "alacritty", "wezterm", "ghostty", "gnome-terminal", "ptyxis", "xterm", "foot")
_SHELL = re.compile(
    r"\b(rm|rmdir|shred|unlink|truncate|dd|mkfs\S*|fdisk|parted|wipefs|sudo|pkexec|doas|su|kill|killall|pkill|reboot|"
    r"poweroff|shutdown|halt|chown|chmod|userdel|crontab)\b|"
    r"\b(dnf|apt|apt-get|flatpak|pip|npm|cargo|brew)\s+(\S+\s+)*?(install|remove|uninstall|upgrade|update|autoremove|publish)|"
    r"\bgit\s+(push|reset|clean|rebase|checkout\s+--|branch\s+-D|merge)|\bgh\s+\S+\s+(create|merge|close|delete|comment)|"
    r"\b(docker|podman|kubectl|systemctl|virsh)\s+(\S+\s+)*?(rm|rmi|prune|delete|stop|restart|down|kill|apply|disable)|"
    r"\b(curl|wget)\b.*\|\s*(ba)?sh|>\s*/dev/sd|\bfind\b.*-delete", re.I)
_COMBOS = {"ctrl+enter": "sending", "ctrl+return": "sending", "shift+delete": "deleting for good",
           "shift+del": "deleting for good", "ctrl+shift+delete": "clearing data", "ctrl+alt+delete": "logging out"}


def risky_name(name: str) -> str | None:
    """The kind of risk in pressing a control with this name, or None."""
    n = _COUNTED.sub("", fold(name)).strip(" .…>»→!*✕×")
    # Long names (a headline, a video's title) are links to read.
    if not n or len(n.split()) > 6 or _HARMLESS.match(n):
        return None
    return next((kind for kind, rx in _STARTS if rx.match(n)), None)


def named_by_user(said: str, name: str) -> bool:
    """Did the command itself name this very control ("kliknij Kup teraz")? Then the yes is already given."""
    s, n = (" ".join(re.findall(r"\w+", fold(t))) for t in (said, name))
    m = re.search(rf"\b(?:kliknij|klik|nacisnij|wcisnij|click|press|tap|hit)(?: \w+){{0,3}}? {re.escape(n)}\b", s) if n else None
    return bool(m and not re.search(r"\b(nie|zanim|gdy|jak|jesli|don t|dont|not|before|if|unless|until|when|after|once)\b", s))


def risky_shell(command: str) -> bool:
    return bool(_SHELL.search(command))


def is_chat(window: dict | None) -> bool:
    """A window where Enter sends: a chat application, or a browser on a chat's page."""
    if not window:
        return False
    text = fold(f"{window.get('app', '')} {window.get('title', '')}")
    return any(re.search(rf"\b{re.escape(c)}", text) for c in CHATS)


def is_terminal(window: dict | None) -> bool:
    app = fold((window or {}).get("app", ""))
    return any(t in app for t in TERMINALS)


def risky_combo(combo: str) -> str | None:
    return _COMBOS.get(combo.lower().replace(" ", ""))
