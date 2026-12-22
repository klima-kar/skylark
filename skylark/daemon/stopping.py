import logging

from skylark.assistant.turns import Turns
from skylark.daemon.feedback import Feedback
from skylark.daemon.routines import RoutinePlayer
from skylark.daemon.text_output import TextOutput
from skylark.desktop.desk import Desk
from skylark.desktop.hands import Hands
from skylark.i18n import tr

log = logging.getLogger("skylark")


class Stopper:
    def __init__(
        self,
        output: TextOutput,
        desk: Desk,
        hands: Hands,
        turns: Turns,
        routines: RoutinePlayer,
        feedback: Feedback,
    ) -> None:
        self._output = output
        self._desk = desk
        self._hands = hands
        self._turns = turns
        self._routines = routines
        self._hud = feedback.hud
        self._voice = feedback.voice
        self._chimes = feedback.chimes
        self._events = feedback.events

    def something_to_stop(self) -> bool:
        return bool(self._voice.speaking or self._turns.running())

    def stop_everything(self) -> bool:
        was_busy = self.something_to_stop() or self._desk.confirm_pending
        self._routines.stop()
        self._voice.stop()
        self._output.cancel()
        self._hands.stop()
        self._desk.refuse()
        log.info("stop: %d turn(s) halted", self._turns.halt())
        message = tr("Stopped") if was_busy else tr("I am not doing anything now")
        self._hud.show(message, kind="stop", busy=False, seconds=2)
        if was_busy:
            self._chimes.play("cancel")
        self._events.changed.emit()
        return was_busy
