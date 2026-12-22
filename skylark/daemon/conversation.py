import logging
import time
from collections.abc import Callable

from skylark.assistant.turns import Turn, Turns, wants_answer
from skylark.brand import NAME
from skylark.config import Config
from skylark.daemon import notifications
from skylark.daemon.background import in_thread
from skylark.daemon.feedback import Feedback
from skylark.daemon.notes import Deeds, screen_note, voice_note
from skylark.daemon.replies import Replies
from skylark.daemon.session import Mode, Session
from skylark.daemon.threads import SendError, Threads
from skylark.i18n import tr
from skylark.voice.speech_text import first_paragraph

FAILURE_SECONDS = 6

log = logging.getLogger("skylark")


class Conversation:
    def __init__(
        self,
        settings: Config,
        threads: Threads,
        turns: Turns,
        replies: Replies,
        deeds: Deeds,
        feedback: Feedback,
        user_is_speaking: Callable[[], bool],
    ) -> None:
        self._settings = settings
        self._threads = threads
        self._turns = turns
        self._replies = replies
        self._deeds = deeds
        self._hud = feedback.hud
        self._voice = feedback.voice
        self._chimes = feedback.chimes
        self._events = feedback.events
        self._user_is_speaking = user_is_speaking

    def send(self, session: Session) -> None:
        self._hud.show(tr("Thinking…"), session.text)
        notes = self._deeds.note() + screen_note(session.screen) + voice_note(self._settings)
        turn = self._turns.start(session.text, session.text + notes)
        pill_shows_the_end = False
        try:
            pill_shows_the_end = self._run(session, turn)
        finally:
            self._finish(turn, pill_shows_the_end)

    def _finish(self, turn: Turn, pill_shows_the_end: bool) -> None:
        said_too_late = self._turns.finish(turn)
        if said_too_late:
            in_thread(self.send, Session(Mode.CONTINUE, texts=said_too_late), name="assistant")
        elif not (pill_shows_the_end or turn.halted or self._turns.running()):
            self._hud.hide()

    def _run(self, session: Session, turn: Turn) -> bool:
        try:
            self._threads.ensure_installed()
        except OSError as error:
            self._notify(tr("{error}. The assistant needs T3 Code.", error=error))
            self._show_failure(str(error))
            return True
        thread = self._thread_for(session)
        if not self._agreed_to_send(turn.prompt, thread):
            return False
        self._chimes.play("sent")
        started = time.monotonic()
        try:
            reply = self._deliver(turn.prompt, thread)
        except SendError as error:
            self._report_unsent(error)
            return True
        seconds, manner = time.monotonic() - started, "spoken" if turn.spoke else "silent"
        log.info("assistant: turn done in %.2f s (%d chars, %s)", seconds, len(reply), manner)
        return self._show_end(turn, reply, session.text)

    def _thread_for(self, session: Session) -> str | None:
        if session.mode is not Mode.CONTINUE:
            return None
        thread = self._threads.last()
        if thread is None:
            self._notify(tr("There is no conversation yet: starting a new one"))
        return thread

    def _agreed_to_send(self, message: str, thread: str | None) -> bool:
        seconds = self._settings.assistant_confirm_seconds
        if seconds <= 0:
            return True
        where = tr("same conversation") if thread else tr("new conversation")
        title = tr("Assistant, {where}: in {seconds:g} s", where=where, seconds=seconds)
        buttons = {"send": tr("Send now"), "cancel": tr("Cancel")}
        if notifications.ask(title, message, buttons, seconds) != "cancel":
            return True
        log.info("assistant: cancelled")
        self._chimes.play("cancel")
        return False

    def _deliver(self, message: str, thread: str | None) -> str:
        return self._threads.continue_with(thread, message) if thread else self._threads.start(message)

    def _report_unsent(self, error: SendError) -> None:
        self._notify(tr("Could not send: {error}", error=error.reason))
        self._show_failure(error.detail)
        if error.rejected_by_t3:
            self._chimes.play("error")

    def _show_end(self, turn: Turn, reply: str, said: str) -> bool:
        if turn.halted or turn.corrections or self._user_is_speaking():
            return False
        if turn.spoke:
            return self._hud.shown == turn.spoke
        if self._settings.speak_replies == "always" or wants_answer(turn.said):
            self._voice.say(first_paragraph(reply))
        return self._replies.show(reply, said)

    def _show_failure(self, detail: str) -> None:
        self._hud.show(tr("It did not work"), detail, kind="stop", busy=False, seconds=FAILURE_SECONDS)

    def _notify(self, text: str) -> None:
        self._events.notice.emit(f"{NAME}: {tr('assistant')}", text)
