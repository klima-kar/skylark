import json
import subprocess
import time
from contextlib import suppress
from typing import Any

from PyQt6.QtCore import QObject, QTimer, pyqtProperty, pyqtSignal, pyqtSlot

from skylark import client, paths
from skylark.settings.jobs import Jobs
from skylark.settings.preferences import Preferences
from skylark.settings.texts import tr

IDLE_POLL_MS = 1000
WINGS_FOLLOW_THE_VOICE_MS = 80
BURST_OF_CHANGES_MS = 250
RELOAD_SECONDS = 0.4
START_SECONDS = 1.5
RECENT_LINES = 30


class Service(QObject):
    changed = pyqtSignal()
    dictated = pyqtSignal()
    restarted = pyqtSignal()

    def __init__(self, jobs: Jobs, settings: Preferences) -> None:
        super().__init__()
        self._jobs = jobs
        self._settings = settings
        self._status: dict[str, Any] = {}
        self._asking = False
        self._sample = ""
        self._reload = QTimer(self, singleShot=True, interval=BURST_OF_CHANGES_MS)
        self._reload.timeout.connect(self._tell_to_reload)
        settings.stored.connect(self._reload.start)
        self.polling = QTimer(self, interval=IDLE_POLL_MS)
        self.polling.timeout.connect(self._ask_for_status)
        self.polling.start()
        self._ask_for_status()

    @pyqtProperty("QVariantMap", notify=changed)
    def status(self) -> dict[str, Any]:
        return self._status

    @pyqtProperty("QVariantList", notify=dictated)
    def history(self) -> list[dict[str, Any]]:
        try:
            lines = paths.HISTORY_FILE.read_text(encoding="utf-8").splitlines()[-RECENT_LINES:]
        except OSError:
            return []
        entries = []
        for line in reversed(lines):
            with suppress(ValueError):
                entries.append(json.loads(line))
        return [_heard(entry) for entry in entries if entry.get("text")]

    @pyqtSlot(str)
    def tell(self, command: str) -> None:
        def complain_when_unreachable(reply: client.Message | None) -> None:
            if reply is None:
                self._jobs.complain(tr("The service is not running. Start it on the Diagnostics page."))

        message = {"cmd": command, "t": time.time()}
        self._jobs.start(lambda: client.send(message), complain_when_unreachable)

    @pyqtSlot(str, "QVariant")
    def setAndHear(self, name: str, value: Any) -> None:
        self._sample = "sound_sample" if name == "sound_volume" else "voice_sample"
        self._settings.set(name, value)

    def reload_and_speak(self) -> None:
        self._sample = "voice_sample"
        self._reload.start()

    @pyqtSlot()
    def restart(self) -> None:
        def report(started: bool) -> None:
            if started:
                self._jobs.say(tr("The service has started again."))
            else:
                self._jobs.complain(tr("The service did not start: look into the log."))
            self.restarted.emit()

        self._jobs.start_once("service", tr("Starting…"), _restart, report)

    def _tell_to_reload(self) -> None:
        sample, self._sample = self._sample, ""

        def reload() -> bool:
            if client.send({"cmd": "reload"}) is None:
                return False
            if sample:
                time.sleep(RELOAD_SECONDS)
                client.send({"cmd": sample})
            return True

        def say_when_unreachable(reached: bool) -> None:
            if not reached:
                self._jobs.say(tr("Saved. It will work once the service runs."))

        self._jobs.start(reload, say_when_unreachable)

    def _ask_for_status(self) -> None:
        if self._asking:
            return
        self._asking = True
        self._jobs.start(lambda: client.send({"cmd": "status"}, timeout=1) or {}, self._show)

    def _show(self, reply: client.Message) -> None:
        self._asking = False
        self.polling.setInterval(WINGS_FOLLOW_THE_VOICE_MS if reply.get("recording") else IDLE_POLL_MS)
        status = {**reply, "alive": bool(reply)}
        if status == self._status:
            return
        dictated = _last_text(status) != _last_text(self._status)
        self._status = status
        self.changed.emit()
        if dictated:
            self.dictated.emit()


def _heard(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "time": str(entry.get("t", ""))[11:16],
        "text": entry["text"],
        "assistant": bool(entry.get("assistant")),
    }


def _last_text(status: client.Message) -> str | None:
    return (status.get("last") or {}).get("text")


def _restart() -> bool:
    command = ["systemctl", "--user", "restart", "skylark.service"]
    try:
        started = subprocess.run(command, capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        started = False
    time.sleep(START_SECONDS)
    return started
