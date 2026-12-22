from typing import Any

from skylark.assistant.tools.exchange import Content, ToolError, ask, screenshots
from skylark.assistant.tools.looking import SEVERAL_MONITORS
from skylark.assistant.tools.monitors import require_inside
from skylark.assistant.tools.parameters import (
    Arguments,
    Flag,
    ListOf,
    Monitor,
    Number,
    Parameters,
    Pixel,
    Text,
    Variants,
)
from skylark.assistant.tools.tool import Effect, tool

LONGEST_SHOW_SECONDS = 3600


_BOX: Parameters = {
    "x": Pixel(required=True),
    "y": Pixel(required=True),
    "w": Number(required=True, minimum=1),
    "h": Number(required=True, minimum=1),
}
_MARKS: dict[str, Parameters] = {
    "circle": {"x": Pixel(required=True), "y": Pixel(required=True), "r": Number(minimum=1)},
    "box": _BOX,
    "highlight": _BOX,
    "arrow": {name: Pixel(required=True) for name in ("x1", "y1", "x2", "y2")},
    "svg": {
        "svg": Text(
            "SVG elements: paths, shapes, text, gradients; no CSS, filters or scripts. Thick bright strokes.",
            required=True,
        ),
        **{side: Number(minimum=0) for side in ("x", "y", "w", "h")},
    },
}


@tool(
    "Look at the screen",
    "Screenshot of what the user sees, with sizes and the mouse position. Use it when they mean something on "
    "screen ('this', 'here') and before pointer. Coordinates for the other tools are pixels of these images.",
    Effect.ONLY_READS,
    monitor=Monitor("cursor = the one with the mouse.", besides=SEVERAL_MONITORS, default="cursor"),
)
def screen_look(monitor: str) -> Content:
    content = screenshots(ask({"cmd": "screen", "monitor": monitor}))
    if not content:
        raise ToolError("skylark daemon returned no screenshot (is it up to date?)")
    return content


def _check_mark(mark: Arguments) -> None:
    match mark:
        case {"type": "arrow", "monitor": monitor}:
            require_inside(monitor, mark["x1"], mark["y1"], "arrow start")
            require_inside(monitor, mark["x2"], mark["y2"], "arrow end")
        case {"type": "svg"}:
            if len(mark.keys() & {"x", "y", "w", "h"}) not in (0, 4):
                raise ToolError("give all of x, y, w, h for the drawing, or none (the whole monitor)")
        case {"monitor": monitor, "x": x, "y": y}:
            require_inside(monitor, x, y, "point")


@tool(
    "Show on screen",
    "Draw on the user's screen: a short text bubble (a number, name or command to copy) and/or marks "
    "pointing at things. Coordinates are pixels of the latest screenshot of that monitor.",
    Effect.CAN_BE_UNDONE,
    text=Text("The bubble: a sentence or a few lines."),
    marks=ListOf(
        "circle: x,y[,r]; box/highlight: x,y (top-left),w,h; arrow: from x1,y1 to x2,y2 (tip); svg: any "
        "drawing, over the whole monitor in screenshot pixels, or into x,y,w,h.",
        default=[],
        item=Variants(
            key="type",
            common={
                "monitor": Monitor(required=True),
                "label": Text(),
                "color": Text("A name or '#ff8800'."),
            },
            variants=_MARKS,
            check=_check_mark,
        ),
    ),
    monitor=Monitor("For the bubble; default: the mouse's, bottom center."),
    x=Pixel("Bubble position; needs y and monitor."),
    y=Pixel(),
    seconds=Number("0 = until screen_clear.", default=10, minimum=0, maximum=LONGEST_SHOW_SECONDS),
    add=Flag("Keep what is already shown.", default=False),
)
def screen_show(
    text: str | None,
    marks: list[Arguments],
    monitor: str | None,
    x: int | None,
    y: int | None,
    seconds: float,
    add: bool,
) -> str:
    items = [*_bubble(text, monitor, x, y), *marks]
    if not items:
        raise ToolError("nothing to show: give 'text' and/or 'marks' (use screen_clear to clear)")
    ask({"cmd": "overlay", "items": items, "seconds": seconds, "replace": not add})
    duration = f"for {seconds:g} s" if seconds else "until cleared"
    return f"ok, showing {len(items)} item(s) {duration}"


def _bubble(text: str | None, monitor: str | None, x: int | None, y: int | None) -> list[dict[str, Any]]:
    placed = x is not None or y is not None
    if not text:
        if placed:
            raise ToolError("'x'/'y' position the text bubble; give 'text' too")
        return []
    bubble: dict[str, Any] = {"type": "text", "text": text}
    if monitor:
        bubble["monitor"] = monitor
    if not placed:
        return [bubble]
    if x is None or y is None:
        raise ToolError("give both 'x' and 'y' for the bubble, or neither")
    if not monitor:
        raise ToolError("'monitor' is required when the bubble has x/y")
    require_inside(monitor, x, y, "bubble anchor")
    return [{**bubble, "x": x, "y": y}]


@tool("Clear the screen overlay", "Remove everything screen_show has drawn.", Effect.CAN_BE_UNDONE)
def screen_clear() -> str:
    ask({"cmd": "overlay", "clear": True})
    return "ok"
