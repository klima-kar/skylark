from typing import Any

from skylark.assistant.turns import Turns
from skylark.brand import NAME
from skylark.daemon.dictation import Dictation, Recording
from skylark.daemon.history import History
from skylark.daemon.session import Mode
from skylark.daemon.transcription import Stage, Transcriber
from skylark.daemon.voice import Voice
from skylark.desktop.hud import Hud
from skylark.i18n import current, into, tr
from skylark.input.shortcuts import Shortcuts
from skylark.speech.backend import Backend, Status

LONGEST_TEXT = 80


class Overview:
    def __init__(
        self,
        dictation: Dictation,
        transcriber: Transcriber,
        backend: Backend,
        voice: Voice,
        turns: Turns,
        hud: Hud,
        history: History,
        shortcuts: Shortcuts,
    ) -> None:
        self._dictation = dictation
        self._transcriber = transcriber
        self._backend = backend
        self._voice = voice
        self._turns = turns
        self._hud = hud
        self._history = history
        self._shortcuts = shortcuts

    def headline(self) -> str:
        if recording := self._dictation.current:
            return _recording(recording)
        if self._transcriber.stage is Stage.TRANSCRIBING:
            return tr("⏳ Recognizing speech…")
        if self._transcriber.stage is Stage.TYPING:
            return tr("⌨️ Typing…")
        if self._voice.speaking:
            return tr("🔊 The assistant is speaking… (the button stops it)")
        if self._dictation.paused:
            return tr("⏸ Paused")
        return _model(self._backend.status())

    def note(self) -> str:
        return into(self._backend.status().note, current())

    def tooltip(self) -> str:
        note = "" if self._dictation.recording else self.note()
        lines = [
            NAME,
            self.headline(),
            note,
            self._last_dictation(),
            tr("Click: start / stop · middle button: pause"),
        ]
        return "\n".join(filter(None, lines))

    def status(self) -> dict[str, Any]:
        model = self._backend.status()
        recording = self._dictation.current
        turn = self._turns.running()
        return {
            "headline": self.headline(),
            "recording": recording is not None,
            "stage": self._transcriber.stage,
            "pending": self._transcriber.pending,
            "paused": self._dictation.paused,
            "gpu": model.gpu,
            "cpu": model.cpu,
            "active": model.active,
            "model": model.model,
            "unload_in_s": None if model.unload_in is None else round(model.unload_in),
            "note": self.note(),
            "last": self._history.last,
            "level": round(self._dictation.level, 3) if recording else 0,
            "kind": recording.session.mode if recording else "",
            "speaking": self._voice.speaking,
            "assistant_working": turn is not None,
            "shortcut_errors": self._shortcuts.errors,
            "assistant": {"said": turn.said, "step": self._hud.shown} if turn else None,
        }

    def _last_dictation(self) -> str:
        last = self._history.last
        if not last or (last.get("error") and not last.get("text")):
            return ""
        text = last.get("text")
        if not text:
            return tr("Last: I did not hear anything")
        return tr(
            "Last ({where} {model}, {seconds:.1f} s after you let go): {text}",
            where=(last.get("backend") or "?").upper(),
            model=last.get("model") or "",
            seconds=last.get("wait_ms", 0) / 1000,
            text=text[:LONGEST_TEXT] + ("…" if len(text) > LONGEST_TEXT else ""),
        )


def _recording(recording: Recording) -> str:
    seconds = recording.recorder.duration
    match recording.session.mode:
        case Mode.NEW:
            return tr("🟢 Command for the assistant (new conversation)… {seconds:.0f} s", seconds=seconds)
        case Mode.CONTINUE:
            return tr("🔵 Continuing with the assistant… {seconds:.0f} s", seconds=seconds)
        case _:
            return tr("🔴 Recording… {seconds:.0f} s", seconds=seconds)


def _model(status: Status) -> str:
    if status.active:
        light = "🟢" if status.active == "gpu" else "🔵"
        return f"{light} {tr('Ready')} · {status.active.upper()} ({status.model}){_time_to_unload(status)}"
    if status.gpu == "loading":
        return tr("🟡 Loading the model on the {where}…", where="GPU")
    if status.cpu == "loading":
        return tr("🟡 Loading the model on the {where}…", where="CPU")
    return tr("⚪ Asleep · the model loads with the first dictation")


def _time_to_unload(status: Status) -> str:
    if status.unload_in is None:
        return ""
    return tr(", unloads in {minutes:.0f} min", minutes=status.unload_in / 60)
