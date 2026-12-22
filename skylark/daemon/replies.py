import re

from skylark.assistant.turns import Turns
from skylark.config import Config
from skylark.daemon.feedback import Feedback
from skylark.i18n import tr
from skylark.voice.speech_text import first_paragraph

LONGEST_SHOWN = 200
SECONDS_TO_NOTICE = 2.5
CHARACTERS_READ_IN_A_SECOND = 18
LONGEST_SHOWN_SECONDS = 12.0


class Replies:
    def __init__(self, settings: Config, turns: Turns, feedback: Feedback) -> None:
        self._settings = settings
        self._turns = turns
        self._hud = feedback.hud
        self._voice = feedback.voice
        self._events = feedback.events

    def speak(self, text: str, wait: bool) -> bool:
        self.show(text)
        if turn := self._turns.running():
            turn.spoke = self._hud.shown
        if not self._settings.tts_enabled:
            return False
        self._voice.say(text, wait, after_current=True)
        return True

    def show(self, text: str, said: str = "") -> bool:
        text = first_paragraph(text, LONGEST_SHOWN)
        if not re.search(r"\w", text):
            return False
        if self._settings.hud:
            seconds = min(LONGEST_SHOWN_SECONDS, SECONDS_TO_NOTICE + len(text) / CHARACTERS_READ_IN_A_SECOND)
            self._hud.show(text, said, kind="ok", busy=False, seconds=seconds, here=True)
        else:
            self._events.notice.emit(tr("Assistant"), text)
        return True
