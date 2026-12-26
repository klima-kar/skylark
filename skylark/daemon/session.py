import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from skylark.background import in_thread

log = logging.getLogger("skylark")


class Mode(StrEnum):
    DICTATE = "dictate"
    NEW = "new"
    CONTINUE = "continue"


class ScreenAtCommand:
    def __init__(self, take: Callable[..., dict[str, Any]], then: Callable[[], None]) -> None:
        self._shot: dict[str, Any] | None = None
        self._thread = in_thread(self._run, take, then, name="screen")

    def wait(self, seconds: float) -> dict[str, Any] | None:
        self._thread.join(seconds)
        return self._shot

    def _run(self, take: Callable[..., dict[str, Any]], then: Callable[[], None]) -> None:
        try:
            self._shot = take(captured=then)
        except Exception as error:
            log.warning("screen for assistant: %s", error)
            then()


@dataclass
class Session:
    mode: Mode = Mode.DICTATE
    by_shortcut: bool = False
    texts: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    released: float | None = None
    text_after_release: float | None = None
    seconds: float = 0.0
    clip: str | None = None
    backends: set[str] = field(default_factory=set)
    models: set[str] = field(default_factory=set)
    recognition_ms: int = 0
    errors: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    answered_a_question: bool = False
    types_at_the_end: bool = False
    untyped: list[str] = field(default_factory=list)
    screen: ScreenAtCommand | None = None

    @property
    def for_assistant(self) -> bool:
        return self.mode is not Mode.DICTATE

    @property
    def may_be_typed_now(self) -> bool:
        return bool(self.untyped) and not self.errors and not self.for_assistant

    @property
    def text(self) -> str:
        return " ".join(filter(None, self.texts))

    @property
    def started_at(self) -> str:
        return datetime.fromtimestamp(self.started).isoformat(timespec="seconds")

    def note_recognition(self, reply: dict[str, Any]) -> None:
        self.backends.add(reply.get("backend") or "?")
        self.models.add(reply.get("model") or "?")
        self.recognition_ms += int(reply.get("ms") or 0)
        if reply.get("dropped"):
            self.dropped.append(reply["dropped"])

    def finish(self) -> None:
        if self.released:
            self.text_after_release = round(time.monotonic() - self.released, 2)

    def summary(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "backend": "+".join(sorted(self.backends)) or None,
            "model": "+".join(sorted(self.models)) or None,
            "seconds": self.seconds,
            "phrases": len(self.texts),
            "ms": self.recognition_ms,
            "wait_ms": round((self.text_after_release or 0) * 1000),
            "dropped": "; ".join(self.dropped) or None,
            "error": "; ".join(self.errors) or None,
            "clip": self.clip,
            "assistant": self.mode if self.for_assistant else None,
        }
