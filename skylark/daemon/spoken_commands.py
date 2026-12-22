import logging
from collections.abc import Callable

from skylark.assistant.turns import Turns, wants_to_stop
from skylark.background import in_thread
from skylark.daemon.conversation import Conversation
from skylark.daemon.feedback import Feedback
from skylark.daemon.session import Mode, Session
from skylark.i18n import tr

log = logging.getLogger("skylark")


class SpokenCommands:
    def __init__(
        self,
        turns: Turns,
        conversation: Conversation,
        feedback: Feedback,
        stop_everything: Callable[[], bool],
        screen_is_locked: Callable[[], bool],
    ) -> None:
        self._turns = turns
        self._conversation = conversation
        self._hud = feedback.hud
        self._chimes = feedback.chimes
        self._stop_everything = stop_everything
        self._screen_is_locked = screen_is_locked

    def take(self, session: Session) -> None:
        if self._screen_is_locked():
            log.info("not done on a locked screen: %s", session.text)
            self._hud.hide()
            self._chimes.play("cancel")
        else:
            in_thread(self._carry_out, session, name="assistant")

    def _carry_out(self, session: Session) -> None:
        if wants_to_stop(session.text):
            self._stop_everything()
        elif session.mode is Mode.CONTINUE and self._turns.correct(session.text):
            log.info("correction for the running turn: %s", session.text)
            self._hud.show(tr("Passing your correction on"), session.text, seconds=0)
        else:
            self._conversation.send(session)
