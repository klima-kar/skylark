"""KWin scripting over D-Bus: the way to see the pointer and the windows on Plasma Wayland.

A one-shot script is loaded into KWin, calls back to this process over D-Bus with its result
and is unloaded again (~3 ms). Needs the Qt event loop running in the main thread.
"""

from __future__ import annotations

import json
import logging
import threading

from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSlot
from PyQt6.QtDBus import QDBusConnection, QDBusMessage

from skylark.paths import RUNTIME_DIR
from skylark.i18n import tr

log = logging.getLogger("skylark.kwin")

SERVICE = "org.skylark.Daemon"
_WRAP = """(function () {
  var out;
  try { out = {ok: true, value: (function () { %s })()}; }
  catch (e) { out = {ok: false, error: String(e)}; }
  callDBus(%s, "/", %s, "Result", %s, JSON.stringify(out));
})();
"""


class KWinError(Exception):
    pass


@pyqtClassInfo("D-Bus Interface", SERVICE)
class _Sink(QObject):
    def __init__(self) -> None:
        super().__init__()
        self.waiting: dict[str, tuple[threading.Event, list[str]]] = {}

    @pyqtSlot(str, str)
    def Result(self, token: str, data: str) -> None:  # noqa: N802 - D-Bus method name
        w = self.waiting.get(token)
        if w:
            w[1].append(data)
            w[0].set()


class KWin:
    def __init__(self) -> None:
        """Main thread."""
        self._sink = _Sink()
        bus = QDBusConnection.sessionBus()
        self.ok = bus.registerService(SERVICE) and bus.registerObject(
            "/", self._sink, QDBusConnection.RegisterOption.ExportAllSlots)
        if not self.ok:
            log.warning("D-Bus %s not registered: no cursor position, no window control", SERVICE)
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._n = 0

    @staticmethod
    def _call(path: str, iface: str, method: str, *args) -> list:
        msg = QDBusMessage.createMethodCall("org.kde.KWin", path, iface, method)
        msg.setArguments(list(args))
        return QDBusConnection.sessionBus().call(msg).arguments()

    def run(self, body: str, timeout: float = 1.0):
        """Run ``body`` (a JavaScript function body) inside KWin and return what it returns."""
        if not self.ok:
            raise KWinError(tr("KWin is not available (KDE Plasma is needed)"))
        scripting = ("/Scripting", "org.kde.kwin.Scripting")
        with self._lock:
            self._n += 1
            # WHY a fixed name: a script left behind by a crash is replaced, not piled up.
            name, token = "skylark-call", str(self._n)
            path = RUNTIME_DIR / "kwin-call.js"
            path.write_text(_WRAP % (body, json.dumps(SERVICE), json.dumps(SERVICE), json.dumps(token)))
            event, got = threading.Event(), []
            self._sink.waiting[token] = (event, got)
            try:
                self._call(*scripting, "unloadScript", name)
                reply = self._call(*scripting, "loadScript", str(path), name)
                if not reply or not isinstance(reply[0], int) or reply[0] < 0:
                    raise KWinError(tr("KWin did not take the script: {error}", error=reply[0] if reply else '–'))
                self._call(f"/Scripting/Script{reply[0]}", "org.kde.kwin.Script", "run")
                event.wait(timeout)
            finally:
                self._sink.waiting.pop(token, None)
                self._call(*scripting, "unloadScript", name)
        if not got:
            raise KWinError(tr("KWin did not answer"))
        out = json.loads(got[0])
        if not out["ok"]:
            raise KWinError(out["error"])
        return out.get("value")

    def cursor(self) -> tuple[int, int] | None:
        """The pointer in global logical coordinates."""
        try:
            p = self.run("var p = workspace.cursorPos; return [p.x, p.y];")
            return round(p[0]), round(p[1])
        except KWinError:
            return None
