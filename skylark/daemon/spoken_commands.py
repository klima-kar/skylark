import logging
import time
from collections.abc import Callable

from skylark.assistant.turns import Turns
from skylark.commands.runner import Done, Runner
from skylark.config import Config
from skylark.daemon.background import in_thread
from skylark.daemon.conversation import Conversation
from skylark.daemon.feedback import Feedback
from skylark.daemon.notes import Deeds
from skylark.daemon.session import Mode, Session
from skylark.i18n import tr

RESULT_SECONDS = 2.5

log = logging.getLogger("skylark")


class SpokenCommands:
    def __init__(
        self,
        settings: Config,
        runner: Runner,
        turns: Turns,
        conversation: Conversation,
        deeds: Deeds,
        feedback: Feedback,
        stop_everything: Callable[[], bool],
    ) -> None:
        self._settings = settings
        self._runner = runner
        self._turns = turns
        self._conversation = conversation
        self._deeds = deeds
        self._hud = feedback.hud
        self._voice = feedback.voice
        self._chimes = feedback.chimes
        self._stop_everything = stop_everything

    def take(self, session: Session) -> None:
        in_thread(self._carry_out, session, name="assistant")

    def _carry_out(self, session: Session) -> None:
        intent = self._runner.understand(session.text) if self._settings.quick_commands else None
        if intent and intent["do"] == "stop":
            self._stop_everything()
        elif session.mode is Mode.CONTINUE and self._turns.correct(session.text):
            log.info("correction for the running turn: %s", session.text)
            self._hud.show(tr("Passing your correction on"), session.text, seconds=0)
        elif intent and (done := self._run(intent)):
            self._report(done, session.text)
        else:
            self._conversation.send(session)

    def _run(self, intent: dict) -> Done | None:
        started = time.monotonic()
        done = self._runner.run(intent)
        result = done.show if done else "assistant"
        log.info("local %s -> %s (%.2f s)", intent, result, time.monotonic() - started)
        return done

    def _report(self, done: Done, said: str) -> None:
        kind = "ok" if done.ok else "stop"
        self._hud.show(done.show, said, kind=kind, busy=False, seconds=RESULT_SECONDS)
        if done.note:
            self._deeds.add(done.note)
        if done.say:
            self._voice.say(done.say)
        elif not done.ok:
            self._chimes.play("cancel")
