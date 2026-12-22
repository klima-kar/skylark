import logging
import subprocess
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field

from skylark import languages
from skylark.brand import ICON, NAME
from skylark.config import Config
from skylark.desktop.background import in_background
from skylark.desktop.errors import DeskError
from skylark.desktop.pen import Pen
from skylark.i18n import tr

log = logging.getLogger("skylark.confirmation")

LONGEST_SHORT_ANSWER_WORDS = 4
_NOTIFICATIONS = ("org.freedesktop.Notifications", "/org/freedesktop/Notifications")

Say = Callable[[str, bool], object]


def yes_or_no(text: str, language: str = "en") -> str | None:
    said = "".join(letter if letter.isalnum() else " " for letter in text.lower()).split()
    own_fillers = languages.load(language, "safety").get("answers", {}).get("filler", [])
    if (_words("no_anywhere") - set(own_fillers)) & set(said):
        return "no"
    while said and said[0] in _words("filler"):
        said.pop(0)
    if not said:
        return None
    first, rest = said[0], set(said[1:])
    if first in _words("no"):
        return "no"
    if first in _words("yes"):
        return "no" if rest & (_words("no") | _words("condition")) else "yes"
    return "yes" if first in _words("yes_alone") and rest <= _words("after_yes_alone") else None


def _words(kind: str) -> set[str]:
    answers = [words["answers"] for words in languages.every("safety").values() if words]
    return {word for words in answers for word in words.get(kind, [])}


@dataclass
class _Question:
    text: str
    detail: str
    timeout: float
    settled: threading.Event = field(default_factory=threading.Event)
    answer: str = "timeout"
    said: str | None = None
    notification: str = ""

    @property
    def shown(self) -> str:
        return f"{self.text}\n\n{self.detail}" if self.detail else self.text

    def settle(self, answer: str, said: str | None = None) -> None:
        self.answer, self.said = answer, said
        self.settled.set()


class Confirmation:
    def __init__(self, config: Config, pen: Pen, say: Say) -> None:
        self._config = config
        self._pen = pen
        self._say = say
        self._question: _Question | None = None

    @property
    def pending(self) -> bool:
        return self._question is not None

    def answer(self, text: str, free: bool = False) -> bool:
        question = self._question
        if question is None or not text.strip():
            return False
        verdict = yes_or_no(text, self._config.user_language)
        short_and_clear = verdict is not None and len(text.split()) <= LONGEST_SHORT_ANSWER_WORDS
        if not free and not short_and_clear:
            return False
        question.settle(verdict or "no", said=text.strip())
        return True

    def refuse(self) -> None:
        if question := self._question:
            question.settle("no", question.said)

    def ask(self, text: str, timeout: float = 30, detail: str = "") -> dict:
        if self.pending:
            raise DeskError("already waiting for another confirmation")
        question = self._question = _Question(text, detail, timeout)
        try:
            self._draw(question)
            self._say(text, False)
            in_background("confirm", lambda: _notify(question))
            question.settled.wait(timeout)
        finally:
            self._question = None
            _close_notification(question)
            with suppress(Exception):
                self._pen.clear()
        log.info("confirm %r -> %s", text[:60], question.answer)
        return {"ok": True, "answer": question.answer, "said": question.said}

    def _draw(self, question: _Question) -> None:
        hint = tr("Yes / No: say it with the button or click it in the notification")
        bubble = {"type": "text", "monitor": None, "text": f"{question.shown}\n\n{hint}"}
        with suppress(Exception):
            self._pen.draw([bubble], seconds=question.timeout)


def _notify(question: _Question) -> None:
    milliseconds = str(int(question.timeout * 1000))
    look = ["-a", NAME, "-i", ICON, "-u", "critical", "-t", milliseconds]
    buttons = ["-A", f"yes={tr('Yes')}", "-A", f"no={tr('No')}"]
    command = ["notify-send", "-p", "--wait", *look, *buttons, tr("The assistant asks"), question.shown]
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as process:
        question.notification = process.stdout.readline().strip()
        pressed = process.stdout.readline().strip()
    if pressed in ("yes", "no") and not question.settled.is_set():
        question.settle(pressed)


def _close_notification(question: _Question) -> None:
    if not question.notification:
        return
    service, path = _NOTIFICATIONS
    method = f"{service}.CloseNotification"
    command = ["gdbus", "call", "--session", "--dest", service, "--object-path", path, "--method", method]
    subprocess.run([*command, question.notification], capture_output=True, timeout=5)
