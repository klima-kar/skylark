from typing import Any

from PyQt6.QtDBus import QDBusConnection, QDBusMessage

_BUS = "org.freedesktop.DBus"
_NAME_PREFIX = "org.mpris.MediaPlayer2."
_OBJECT, _PLAYER = "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player"
_REPEATS_OTHER_PLAYERS = "playerctld"
_PHONE = "kdeconnect"
_CALL_TIMEOUT_MS = 1000
_STATUSES_TO_PLAY = ("Paused", "Playing", "Stopped")
_STATUSES_TO_CONTROL = ("Playing", "Paused")


class MediaPlayers:
    def __init__(self) -> None:
        self._paused_here = ""

    def send(self, command: str) -> bool:
        player = self._best_for(_STATUSES_TO_PLAY if command == "Play" else _STATUSES_TO_CONTROL)
        if player is None:
            return False
        _call(player, _OBJECT, _PLAYER, command)
        if command == "Pause":
            self._paused_here = player
        return True

    def _best_for(self, wanted_statuses: tuple[str, ...]) -> str | None:
        statuses = {player: _status(player) for player in sorted(_running(), key=self._preference)}
        return next(
            (player for wanted in wanted_statuses for player, status in statuses.items() if status == wanted),
            None,
        )

    def _preference(self, player: str) -> tuple[bool, bool]:
        return player != self._paused_here, _PHONE in player


def _running() -> list[str]:
    names = _first(_call(_BUS, "/org/freedesktop/DBus", _BUS, "ListNames"), [])
    return [name for name in names if name.startswith(_NAME_PREFIX) and _REPEATS_OTHER_PLAYERS not in name]


def _status(player: str) -> str:
    return _first(_call(player, _OBJECT, f"{_BUS}.Properties", "Get", _PLAYER, "PlaybackStatus"), "")


def _call(service: str, path: str, interface: str, method: str, *arguments: Any) -> list[Any]:
    message = QDBusMessage.createMethodCall(service, path, interface, method)
    message.setArguments(list(arguments))
    return QDBusConnection.sessionBus().call(message, timeout=_CALL_TIMEOUT_MS).arguments()


def _first(reply: list[Any], default: Any) -> Any:
    return reply[0] if reply else default
