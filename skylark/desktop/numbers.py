import time
from dataclasses import dataclass

from skylark.desktop import targets
from skylark.desktop.accessibility import Control
from skylark.desktop.desk import Desk
from skylark.desktop.errors import Refused
from skylark.desktop.geometry import center
from skylark.desktop.named_controls import NamedControls
from skylark.desktop.windows import Window
from skylark.i18n import tr

SECONDS_SHOWN = 60
MOST_NUMBERS = 300
RAISED_BY_PIXELS = 4
OVERLAY_TAG = "numbers"


@dataclass(frozen=True)
class _Numbered:
    until: float
    window: Window
    controls: list[Control]


class Numbers:
    def __init__(self, desk: Desk, named_controls: NamedControls) -> None:
        self._desk = desk
        self._named_controls = named_controls
        self._numbered: _Numbered | None = None

    @property
    def shown(self) -> bool:
        return self._numbered is not None and time.monotonic() < self._numbered.until

    def show(self, window: Window | None = None, controls: list[Control] | None = None) -> int:
        window = window or self._named_controls.window()
        numbered = self._worth_a_number(controls or self._named_controls.visible_in(window))
        if not numbered:
            raise Refused(tr("there is nothing to click in this window"))
        overlay = self._desk.overlay()
        if overlay is None:
            raise Refused(tr("drawing on the screen does not work"))
        tags = [
            [control["x"], control["y"] - RAISED_BY_PIXELS, str(number)]
            for number, control in enumerate(numbered, 1)
        ]
        overlay.show([{"type": "tags", "tags": tags}], seconds=SECONDS_SHOWN, tag=OVERLAY_TAG)
        self._numbered = _Numbered(time.monotonic() + SECONDS_SHOWN, window, numbered)
        return len(numbered)

    def click(self, number: int) -> Control:
        if not self.shown:
            raise Refused(tr("there are no numbers on the screen"))
        numbered = self._numbered
        if not 1 <= number <= len(numbered.controls):
            raise Refused(tr("the numbers go from 1 to {last}", last=len(numbered.controls)))
        self.hide()
        now = self._desk.windows.by_id(numbered.window["id"])
        if now is None or (now["x"], now["y"]) != (numbered.window["x"], numbered.window["y"]):
            raise Refused(tr("the window has changed: show the numbers again"))
        control = numbered.controls[number - 1]
        self._named_controls.press(control, now)
        return control

    def hide(self) -> None:
        self._numbered = None
        if overlay := self._desk.overlay():
            overlay.clear(OVERLAY_TAG)

    def _worth_a_number(self, controls: list[Control]) -> list[Control]:
        useful = targets.without_rows_that_have_a_button(controls)
        reachable = [control for control in useful if self._desk.spot(*center(control))]
        return targets.in_reading_order(reachable[:MOST_NUMBERS])
