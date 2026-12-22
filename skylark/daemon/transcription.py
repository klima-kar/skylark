import logging
import os
import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from itertools import count
from pathlib import Path
from typing import Any, Protocol

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal

from skylark.daemon import clips
from skylark.daemon.background import in_thread
from skylark.daemon.feedback import Feedback
from skylark.daemon.session import Mode, Session
from skylark.daemon.text_output import TextOutput
from skylark.i18n import tr
from skylark.speech.backend import IO_DIR, Backend, WorkerError
from skylark.speech.recorder import RATE

SHORTEST_CLIP_SECONDS = 0.25

log = logging.getLogger("skylark")


class Stage(StrEnum):
    IDLE = ""
    TRANSCRIBING = "transcribing"
    TYPING = "typing"


class Questions(Protocol):
    def answer(self, text: str, free: bool = False) -> bool: ...


@dataclass(frozen=True)
class _Job:
    audio: np.ndarray
    session: Session
    final: bool


class Transcriber(QObject):
    finished = pyqtSignal(object)

    def __init__(
        self,
        backend: Backend,
        output: TextOutput,
        questions: Questions,
        feedback: Feedback,
        on_command: Callable[[Session], None],
    ) -> None:
        super().__init__()
        self.stage = Stage.IDLE
        self.pending = 0
        self._backend = backend
        self._output = output
        self._questions = questions
        self._hud = feedback.hud
        self._events = feedback.events
        self._on_command = on_command
        self._pending_lock = threading.Lock()
        self._jobs: queue.Queue[_Job] = queue.Queue()
        in_thread(self._work, name="jobs")

    @property
    def busy(self) -> bool:
        return bool(self.stage or self.pending)

    def submit(self, audio: np.ndarray, session: Session, final: bool = False) -> None:
        self._count(1)
        self._jobs.put(_Job(audio, session, final))
        self._events.changed.emit()

    def transcribe_file(self, path: str, for_assistant: bool) -> dict[str, Any]:
        clip = IO_DIR / f"file-{os.getpid()}-{time.monotonic_ns()}.f32"
        try:
            clips.load(path).tofile(clip)
            self._backend.prepare()
            started = time.monotonic()
            reply = self._backend.transcribe(str(clip), assistant=for_assistant)
            reply["wait_ms"] = round((time.monotonic() - started) * 1000)
            self._events.changed.emit()
            return reply
        except Exception as error:
            return {"error": f"{type(error).__name__}: {error}"}
        finally:
            clip.unlink(missing_ok=True)

    def _work(self) -> None:
        for number in count(1):
            job = self._jobs.get()
            self._process(job, IO_DIR / f"clip-{os.getpid()}-{number}.f32")
            if job.final:
                self._finish(job.session)
            else:
                self._events.changed.emit()

    def _process(self, job: _Job, clip: Path) -> None:
        try:
            self._enter(Stage.TRANSCRIBING)
            if job.audio.size >= RATE * SHORTEST_CLIP_SECONDS:
                self._use(self._recognize(job, clip), job)
        except WorkerError as error:
            job.session.errors.append(str(error))
        except Exception as error:
            log.exception("job failed")
            job.session.errors.append(f"{type(error).__name__}: {error}")
        finally:
            clip.unlink(missing_ok=True)
            self.stage = Stage.IDLE
            self._count(-1)

    def _recognize(self, job: _Job, clip: Path) -> str:
        session = job.session
        clip.parent.mkdir(parents=True, exist_ok=True)
        job.audio.astype(np.float32).tofile(clip)
        reply = self._backend.transcribe(str(clip), context=session.text, assistant=session.for_assistant)
        session.note_recognition(reply)
        return reply.get("text", "")

    def _use(self, text: str, job: _Job) -> None:
        session = job.session
        if not text:
            return
        if session.for_assistant:
            session.texts.append(text)
            if not job.final:
                self._hud.show(session.text, kind=f"listen_{session.mode}", live=True)
        elif session.answered_a_question or self._questions.answer(text):
            log.info("dictation answered a confirmation: %s", text)
            session.answered_a_question = True
            session.texts.append(text)
        else:
            self._enter(Stage.TYPING)
            self._output.type(text, after_shortcut=session.by_shortcut)
            session.texts.append(text)

    def _finish(self, session: Session) -> None:
        session.finish()
        if session.for_assistant:
            self._hand_over(session)
        self.finished.emit(session)

    def _hand_over(self, session: Session) -> None:
        said = session.text
        if not said:
            self._hud.show(tr("I did not hear anything"), kind="stop", busy=False, seconds=2)
        elif session.errors:
            return
        elif self._questions.answer(said, free=session.mode is Mode.CONTINUE):
            log.info("assistant command answered a confirmation: %s", said)
            self._hud.show(said, kind="ok", busy=False, seconds=2)
        else:
            log.info("assistant: text ready %.2f s after release", session.text_after_release or 0)
            self._on_command(session)

    def _enter(self, stage: Stage) -> None:
        self.stage = stage
        self._events.changed.emit()

    def _count(self, change: int) -> None:
        with self._pending_lock:
            self.pending += change
