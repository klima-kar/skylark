from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from skylark.desktop.accessibility import Control
    from skylark.desktop.windows import Window


class DeskError(Exception):
    pass


class Refused(Exception):
    pass


class Ambiguous(Refused):
    def __init__(self, text: str, window: "Window", controls: "list[Control]") -> None:
        super().__init__(text)
        self.window = window
        self.controls = controls
