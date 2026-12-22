import logging
from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, pyqtSignal

from skylark.assistant.turns import Turns
from skylark.daemon.desktop_requests import DesktopRequests
from skylark.daemon.messages import Message, Reply, failure
from skylark.daemon.overview import Overview
from skylark.daemon.transcription import Transcriber

log = logging.getLogger("skylark")

QtThreadCommand = Callable[[Message], object]


class Requests(QObject):
    _for_the_qt_thread = pyqtSignal(dict)

    def __init__(
        self,
        overview: Overview,
        transcriber: Transcriber,
        turns: Turns,
        desktop: DesktopRequests,
        controls: dict[str, QtThreadCommand],
    ) -> None:
        super().__init__()
        self._overview = overview
        self._transcriber = transcriber
        self._turns = turns
        self._desktop = desktop
        self._controls = controls
        self._for_the_qt_thread.connect(self._control)

    def answer(self, message: Message) -> Reply:
        name = message.get("cmd")
        if name == "status":
            return self._overview.status()
        if name == "transcribe":
            return self._transcriber.transcribe_file(message.get("path", ""), bool(message.get("assistant")))
        if name == "hook":
            return self._hook(message.get("event"))
        if name in self._desktop.commands:
            return self._desktop.answer(message)
        self._for_the_qt_thread.emit(message)
        return {"ok": True}

    def _hook(self, event: Any) -> Reply:
        try:
            return {"ok": True, "reply": self._turns.hook(_in_our_words(event))}
        except Exception as error:
            log.exception("hook")
            return failure(error)

    def _control(self, message: Message) -> None:
        log.debug("command %s", message)
        if command := self._controls.get(str(message.get("cmd"))):
            command(message)


def _in_our_words(event: dict[str, Any]) -> Message:
    return {
        "event": event.get("hook_event_name"),
        "session": event.get("session_id"),
        "prompt": event.get("prompt"),
        "tool": event.get("tool_name"),
        "input": event.get("tool_input"),
    }
