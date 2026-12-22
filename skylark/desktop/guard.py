import logging
import time
from collections.abc import Callable

from skylark.desktop import safety
from skylark.desktop.accessibility import Control, Controls, ControlsError
from skylark.desktop.desk import Desk
from skylark.desktop.errors import Refused
from skylark.desktop.geometry import area, contains
from skylark.desktop.windows import Window
from skylark.i18n import tr

log = logging.getLogger("skylark.guard")

SECONDS_A_YES_LASTS = 60
SECONDS_TO_ANSWER = 30
ENTER_KEYS = ("enter", "return", "kpenter")
LINE_CLEARING_COMBOS = ("esc", "ctrl+c", "ctrl+u")
TERMINAL_HISTORY_COMBOS = ("up", "ctrl+r", "ctrl+p")


class Guard:
    def __init__(self, desk: Desk, controls: Controls, said: Callable[[], str]) -> None:
        self._desk = desk
        self._controls = controls
        self._said = said
        self._allowed_until = 0.0
        self._typed = ""
        self._recalled_from_history = False

    def grant(self) -> None:
        self._allowed_until = time.monotonic() + SECONDS_A_YES_LASTS

    def use_grant(self) -> bool:
        allowed = time.monotonic() < self._allowed_until
        self._allowed_until = 0.0
        return allowed

    def typed(self, text: str) -> None:
        self._typed += text

    def pressed(self, combo: str) -> None:
        keys = _plain(combo)
        if _ends_with_enter(keys) or keys in LINE_CLEARING_COMBOS:
            self._typed, self._recalled_from_history = "", False
        elif keys in TERMINAL_HISTORY_COMBOS and not self._typed:
            self._recalled_from_history = True

    def check_combo(self, combo: str) -> None:
        keys = _plain(combo)
        if risk := safety.risky_combo(keys):
            question = tr(
                "The assistant wants to press {combo}: {risk}. Allow it?", combo=combo, risk=tr(risk)
            )
            self._ask(risk, question)
        elif _ends_with_enter(keys):
            self._check_enter(keys, self._desk.windows.active())

    def check_point(self, x: float, y: float) -> None:
        shown = (window for window in self._desk.windows.list() if not window["minimized"])
        window = next((window for window in shown if contains(window, x, y)), None)
        if window is None:
            return
        under = [control for control in self._controls_if_described(window) if contains(control, x, y)]
        if under:
            self.check_control(min(under, key=area), window)

    def check_control(self, control: Control, window: Window) -> None:
        name = control["name"]
        risk = None if control.get("edit") else safety.risky_name(name)
        if risk is None or safety.named_by_user(self._said(), name):
            return
        title = window["title"][:60]
        self._ask(
            risk,
            tr("The assistant wants to click “{name}” in {window}. Allow it?", name=name[:60], window=title),
        )

    def _check_enter(self, keys: str, window: Window | None) -> None:
        in_terminal = safety.is_terminal(window)
        if in_terminal and safety.risky_shell(self._typed):
            question = tr(
                "The assistant wants to run a command in the terminal that changes something. Allow it?"
            )
            self._ask("command", question, self._typed)
        elif in_terminal and self._recalled_from_history:
            question = tr("The assistant wants to repeat a command from the terminal's history. Allow it?")
            self._ask("command", question)
        elif window and safety.is_chat(window):
            title = window["title"][:60]
            question = tr("The assistant wants to send a message in {window}. Allow it?", window=title)
            self._ask("sending", question, self._typed)
        elif window and "+" not in keys:
            self._check_focused_button(window)

    def _check_focused_button(self, window: Window) -> None:
        buttons = (control for control in self._controls_if_described(window) if not control.get("edit"))
        focused = next((button for button in buttons if button.get("focused")), None)
        if focused and (risk := safety.risky_name(focused["name"])):
            self._ask(risk, tr("The assistant wants to press “{name}”. Allow it?", name=focused["name"]))

    def _controls_if_described(self, window: Window) -> list[Control]:
        try:
            return self._controls.list(window, quick=True)
        except ControlsError as error:
            log.debug("controls of %s: %s", window["app"], error)
            return []

    def _ask(self, risk: str, question: str, detail: str = "") -> None:
        if self.use_grant():
            return
        log.info("asking (%s): %s", risk, question)
        reply = self._desk.confirm(question, SECONDS_TO_ANSWER, detail=detail.strip()[:300])
        if reply["answer"] == "yes":
            return
        if reply["answer"] == "timeout":
            raise Refused("the user did not answer the question: this was not done")
        said = f" They said: “{reply['said']}”." if reply.get("said") else ""
        raise Refused(f"the user did not allow it: this was not done, and do not try it another way.{said}")


def _plain(combo: str) -> str:
    return combo.lower().replace(" ", "")


def _ends_with_enter(keys: str) -> bool:
    return keys.split("+")[-1] in ENTER_KEYS
