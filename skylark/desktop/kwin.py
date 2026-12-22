import json
import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusMessage

from skylark.i18n import tr
from skylark.paths import RUNTIME_DIR

log = logging.getLogger("skylark.kwin")

SERVICE = "org.skylark.Daemon"
KWIN = "org.kde.KWin"
REPLACED_BY_THE_NEXT_CALL = "skylark-call"
_SCRIPTING = ("/Scripting", "org.kde.kwin.Scripting")
_REPLYING_SCRIPT = """(function () {
  var reply;
  try { reply = {ok: true, value: (function () { %(body)s })()}; }
  catch (error) { reply = {ok: false, error: String(error)}; }
  callDBus(%(service)s, "/", %(service)s, "Result", %(token)s, JSON.stringify(reply));
})();
"""


class KWinError(Exception):
    pass


@dataclass
class _Call:
    answered: threading.Event = field(default_factory=threading.Event)
    reply: str = ""


@pyqtClassInfo("D-Bus Interface", SERVICE)
class _Replies(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.waiting: dict[str, _Call] = {}

    @pyqtSlot(str, str)
    def Result(self, token: str, reply: str) -> None:
        if call := self.waiting.get(token):
            call.reply = reply
            call.answered.set()


class KWin:
    def __init__(self) -> None:
        self._replies = _Replies()
        bus = QDBusConnection.sessionBus()
        self.ok = bus.registerService(SERVICE) and bus.registerObject(
            "/", self._replies, QDBusConnection.RegisterOption.ExportAllSlots
        )
        if not self.ok:
            log.warning("D-Bus %s not registered: no cursor position, no window control", SERVICE)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        self._one_at_a_time = threading.Lock()
        self._calls = 0

    def run(self, body: str, timeout: float = 1.0) -> Any:
        if not self.ok:
            raise KWinError(tr("KWin is not available (KDE Plasma is needed)"))
        with self._one_at_a_time:
            self._calls += 1
            reply = self._reply_to(body, str(self._calls), timeout)
        if not reply:
            raise KWinError(tr("KWin did not answer"))
        result = json.loads(reply)
        if not result["ok"]:
            raise KWinError(result["error"])
        return result.get("value")

    def cursor(self) -> tuple[int, int] | None:
        try:
            x, y = self.run("var position = workspace.cursorPos; return [position.x, position.y];")
        except KWinError:
            return None
        return round(x), round(y)

    def _reply_to(self, body: str, token: str, timeout: float) -> str:
        call = self._replies.waiting[token] = _Call()
        try:
            self._start(
                _REPLYING_SCRIPT % {"body": body, "service": json.dumps(SERVICE), "token": json.dumps(token)}
            )
            call.answered.wait(timeout)
        finally:
            self._replies.waiting.pop(token, None)
            _call(*_SCRIPTING, "unloadScript", REPLACED_BY_THE_NEXT_CALL)
        return call.reply

    @staticmethod
    def _start(script: str) -> None:
        path = RUNTIME_DIR / "kwin-call.js"
        path.write_text(script)
        _call(*_SCRIPTING, "unloadScript", REPLACED_BY_THE_NEXT_CALL)
        match _call(*_SCRIPTING, "loadScript", str(path), REPLACED_BY_THE_NEXT_CALL):
            case [int(number), *_] if number >= 0:
                _call(f"/Scripting/Script{number}", "org.kde.kwin.Script", "run")
            case refusal:
                raise KWinError(
                    tr("KWin did not take the script: {error}", error=refusal[0] if refusal else "–")
                )


def _call(path: str, interface: str, method: str, *arguments: Any) -> list:
    message = QDBusMessage.createMethodCall(KWIN, path, interface, method)
    message.setArguments(list(arguments))
    return QDBusConnection.sessionBus().call(message).arguments()
