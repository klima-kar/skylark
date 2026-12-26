import time
from collections.abc import Callable, Set
from dataclasses import dataclass
from functools import partial

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal

from skylark.background import in_thread
from skylark.brand import NAME
from skylark.config import Config
from skylark.daemon import clips
from skylark.daemon.feedback import Feedback
from skylark.daemon.listening import Listening
from skylark.daemon.session import Mode, Session
from skylark.daemon.text_output import Modifiers, TextOutput
from skylark.daemon.transcription import Draft, Transcriber
from skylark.i18n import tr
from skylark.speech.backend import Backend
from skylark.speech.recorder import RATE, Recorder

SHORTEST_RECORDING_SECONDS = 0.2
WITHOUT_A_KEY = "none"
START_SOUNDS = {
    Mode.DICTATE: "start",
    Mode.NEW: "assistant",
    Mode.CONTINUE: "assistant_continue",
}


@dataclass(frozen=True)
class Recording:
    recorder: Recorder
    session: Session


class Dictation(QObject):
    _limit_reached = pyqtSignal()
    _level_changed = pyqtSignal(float)
    command_began = pyqtSignal(object)

    def __init__(
        self,
        settings: Config,
        make_recorder: Callable[..., Recorder],
        modifiers: Modifiers,
        backend: Backend,
        transcriber: Transcriber,
        output: TextOutput,
        listening: Listening,
        feedback: Feedback,
        screen_is_locked: Callable[[], bool],
    ) -> None:
        super().__init__()
        self.current: Recording | None = None
        self.paused = False
        self.level = 0.0
        self._last_release = 0.0
        self._settings = settings
        self._make_recorder = make_recorder
        self._modifiers = modifiers
        self._backend = backend
        self._transcriber = transcriber
        self._output = output
        self._listening = listening
        self._screen_is_locked = screen_is_locked
        self._voice = feedback.voice
        self._chimes = feedback.chimes
        self._events = feedback.events
        self._level_changed.connect(self._set_level)
        self._limit_reached.connect(self._stop_at_the_limit)

    @property
    def recording(self) -> bool:
        return self.current is not None

    def shortcut_pressed(self, action: str) -> None:
        if not self.recording:
            self.press(time.time(), shortcut=Mode(action))
        elif not self._settings.shortcut_hold:
            self.release(time.time())

    def shortcut_released(self, _action: str) -> None:
        if self._settings.shortcut_hold:
            self.release(time.time())

    def toggle(self) -> None:
        if self.recording:
            self.release(time.time())
        else:
            self.press(time.time())

    def press(self, at: float, shortcut: Mode | None = None) -> None:
        self._voice.stop()
        came_after_its_own_release = at < self._last_release
        if self.recording or self.paused or came_after_its_own_release:
            return
        if self._screen_is_locked():
            self._chimes.play("cancel")
            return
        session = Session(by_shortcut=shortcut is not None)
        recorder = self._recorder_for(session)
        self.current = Recording(recorder, session)
        try:
            recorder.start()
        except OSError as error:
            self.current = None
            self._events.failed.emit(tr("Cannot record: {error}", error=error))
            return
        self._address(session, shortcut or self._mode_of_held_keys())
        self._chimes.play(START_SOUNDS[session.mode])
        in_thread(self._backend.prepare, name="prepare")
        self._events.changed.emit()

    def release(self, at: float) -> None:
        self._last_release = max(self._last_release, at)
        ended, self.current = self.current, None
        if ended is None:
            return
        self.level = 0.0
        recorder, session = ended.recorder, ended.session
        too_short = recorder.duration < self._settings.min_record_seconds
        if recorder.phrases == 0:
            self._notice_late_modifier(session)
        in_thread(self._finish, recorder, session, too_short, name="finish")
        self._events.changed.emit()

    def cancel(self) -> None:
        dropped, self.current = self.current, None
        if dropped:
            in_thread(dropped.recorder.stop)
            self._chimes.play("cancel")
        self._output.cancel()
        self._events.changed.emit()

    def toggle_pause(self) -> None:
        self.set_paused(not self.paused)

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        if paused:
            self.cancel()
        self._events.changed.emit()

    def _recorder_for(self, session: Session) -> Recorder:
        return self._make_recorder(
            self._settings.max_record_seconds,
            self._level_changed.emit,
            self._limit_reached.emit,
            on_phrase=partial(self._take_phrase, session),
            on_lull=partial(self._transcriber.draft, session),
            pause_s=self._settings.phrase_pause_ms / 1000,
            source=self._settings.microphone,
        )

    def _finish(self, recorder: Recorder, session: Session, too_short: bool) -> None:
        rest, whole = recorder.stop(), recorder.all_audio()
        if recorder.error and whole.size == 0:
            self._events.notice.emit(f"{NAME}: {tr('microphone')}", recorder.error)
            return
        if (too_short or whole.size < RATE * SHORTEST_RECORDING_SECONDS) and recorder.phrases == 0:
            if session.for_assistant:
                self._listening.end()
            self._chimes.play("cancel")
            return
        self._chimes.play("stop")
        session.seconds = round(whole.size / RATE, 1)
        session.clip = clips.save(whole, self._settings.keep_clips)
        session.released = time.monotonic()
        self._transcriber.submit(rest, session, final=True, draft=recorder.draft)

    def _take_phrase(self, session: Session, audio: np.ndarray, draft: Draft | None) -> bool:
        if not session.texts:
            self._notice_late_modifier(session)
        if not self._transcribes_while_recording():
            return False
        if self._would_type_commands(session):
            session.types_at_the_end = True
        self._transcriber.submit(audio, session, draft=draft)
        return True

    def _would_type_commands(self, session: Session) -> bool:
        if session.for_assistant:
            return False
        held_shortcut = session.by_shortcut and self._settings.shortcut_hold
        return held_shortcut or (bool(self._modifiers.held()) and not self._modifiers.can_lift())

    def _transcribes_while_recording(self) -> bool:
        if self._settings.stream != "gpu":
            return self._settings.stream != "never"
        status = self._backend.status()
        every_pass_costs_the_same_seconds = status.cpu != "off" and status.gpu == "off"
        return not every_pass_costs_the_same_seconds

    def _notice_late_modifier(self, session: Session) -> None:
        if session.by_shortcut or session.mode is not self._mode_of(held=set()):
            return
        mode = self._mode_of_held_keys()
        if mode is session.mode:
            return
        if session.for_assistant:
            self._listening.end()
        self._address(session, mode)

    def _address(self, session: Session, mode: Mode) -> None:
        session.mode = mode if self._settings.assistant_enabled else Mode.DICTATE
        if session.for_assistant:
            self._listening.begin(session, self._is_recorded)
            self.command_began.emit(session.mode)

    def _mode_of_held_keys(self) -> Mode:
        return self._mode_of(self._modifiers.held())

    def _mode_of(self, held: Set[str]) -> Mode:
        settings = self._settings
        if not settings.assistant_enabled:
            return Mode.DICTATE
        keys = {
            settings.assistant_continue_key: Mode.CONTINUE,
            settings.assistant_new_key: Mode.NEW,
            settings.dictate_key: Mode.DICTATE,
        }
        pressed = (mode for key, mode in keys.items() if key in held)
        return next(pressed, keys.get(WITHOUT_A_KEY, Mode.DICTATE))

    def _is_recorded(self, session: Session) -> bool:
        current = self.current
        return current is not None and current.session is session

    def _set_level(self, level: float) -> None:
        self.level = level

    def _stop_at_the_limit(self) -> None:
        was_recording = self.recording
        self.release(time.time())
        if was_recording:
            seconds = self._settings.max_record_seconds
            message = tr("The recording was stopped after {seconds:g} s", seconds=seconds)
            self._events.notice.emit(NAME, message)
