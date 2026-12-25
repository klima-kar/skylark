from typing import Any

from skylark.assistant.tools.exchange import Content, ToolError, ask, with_screenshots
from skylark.assistant.tools.looking import LOOK_AFTER
from skylark.assistant.tools.monitors import require_inside
from skylark.assistant.tools.parameters import (
    Arguments,
    Choice,
    Flag,
    KeyCombination,
    Keystrokes,
    ListOf,
    Monitor,
    Number,
    Parameters,
    Pixel,
    Text,
    Variants,
    WholeNumber,
)
from skylark.assistant.tools.tool import Effect, tool
from skylark.assistant.tools.windows import window_line

SECONDS_WITH_A_QUESTION_TO_THE_USER = 60.0
LONGEST_TYPING_SECONDS = 150.0
LONGEST_BATCH_SECONDS = 200.0
TYPED_PER_SECOND = 20
SCROLL_NOTCHES = 3
BUTTONS = ("click", "double_click", "right_click", "middle_click")
CONTROL_STATES = ("edit", "checked", "selected", "focused", "disabled")

_TARGET: Parameters = {
    "name": Text("The text on the button, link or field, as written there.", required=True),
    "window": Text("Application or title words; default: the active window."),
    "role": Text("Only this kind: 'link', 'button', 'entry'…"),
    "nth": WholeNumber("Which one, when several have that name.", minimum=1),
    "button": Choice("Default: click.", options=BUTTONS),
}
_POINT: Parameters = {
    "monitor": Monitor(required=True),
    "x": Pixel(required=True),
    "y": Pixel(required=True),
}
_STEPS: dict[str, Parameters] = {
    "move": _POINT,
    **dict.fromkeys(BUTTONS, _POINT),
    "scroll": {**_POINT, "amount": WholeNumber(default=SCROLL_NOTCHES, minimum=-50, maximum=50)},
    "click_on": _TARGET,
    "type": {"text": Keystrokes(required=True), "press_enter": Flag()},
    "keys": {"combo": KeyCombination(required=True)},
    "open_url": {"url": Text(required=True)},
    "wait": {"seconds": Number(default=0.3, minimum=0, maximum=10)},
}


def _check_step(step: Arguments) -> None:
    if "monitor" in step:
        require_inside(step["monitor"], step["x"], step["y"], "point")


@tool(
    "Batch desktop actions",
    "Several steps in ONE call: click_on (name; prefer it to coordinates), clicks, move and scroll "
    "(monitor, x, y; amount), type (text, press_enter), keys (combo), open_url, wait (seconds). Call "
    "confirm before anything final.",
    Effect.MAY_BE_FINAL,
    steps=ListOf(
        required=True,
        at_most=30,
        item=Variants(key="action", common={}, variants=_STEPS, check=_check_step),
    ),
    **LOOK_AFTER,
)
def act(steps: list[Arguments], **look: Any) -> Content:
    busy = sum(step.get("seconds", 0) + len(step.get("text", "")) / TYPED_PER_SECOND for step in steps)
    timeout = min(LONGEST_BATCH_SECONDS, SECONDS_WITH_A_QUESTION_TO_THE_USER + busy)
    reply = ask({"cmd": "act", "steps": steps, **look}, timeout)
    summary = f"ok, completed {reply.get('done', len(steps))} step(s)"
    return with_screenshots("\n".join([summary, *(reply.get("notes") or [])]), reply)


@tool(
    "Click by name",
    "Click a button, link, tab, menu item or field BY ITS NAME: no screenshot, no coordinates, faster and "
    "surer than pointer. Several with that name: you get the list, then give a fuller name or nth. None: "
    "the error lists the closest names; offer them to the user, do not search other windows. If the "
    "window does not describe its controls, it says so: then screen_look and pointer.",
    Effect.MAY_BE_FINAL,
    **_TARGET,
    **LOOK_AFTER,
)
def click_on(**target_and_look: Any) -> Content:
    reply = ask({"cmd": "click_on", **target_and_look}, SECONDS_WITH_A_QUESTION_TO_THE_USER)
    return with_screenshots(f"ok, {'; '.join(reply.get('notes') or ['clicked'])}", reply)


@tool(
    "List controls",
    "Names, kinds and positions of the buttons, links and fields in a window, without a screenshot.",
    Effect.ONLY_READS,
    window=_TARGET["window"],
    query=Text("Best matches first."),
    limit=WholeNumber(default=80, minimum=1, maximum=400),
)
def controls(window: str | None, query: str | None, limit: int) -> str:
    reply = ask({"cmd": "controls", "window": window, "query": query, "limit": limit})
    found = reply.get("controls") or []
    order = ", best match first:" if query else ":"
    header = [window_line(reply["window"]), f"{len(found)} of {reply.get('total')} controls{order}"]
    return "\n".join([*header, *map(_control_line, found)])


@tool(
    "Mouse",
    "Move, click or scroll at screenshot coordinates, for things without a name. Call confirm before "
    "anything final.",
    Effect.MAY_BE_FINAL,
    action=Choice(options=("move", *BUTTONS, "scroll"), required=True),
    **_POINT,
    amount=WholeNumber("scroll only: notches, > 0 down, < 0 up; default 3.", minimum=-50, maximum=50),
    **LOOK_AFTER,
)
def pointer(action: str, monitor: str, x: int, y: int, amount: int | None, **look: Any) -> Content:
    require_inside(monitor, x, y, "point")
    if action != "scroll" and amount is not None:
        raise ToolError("'amount' is only for action 'scroll'")
    if amount == 0:
        raise ToolError("'amount' must not be 0 (positive scrolls down, negative up)")
    message = {"cmd": "pointer", "action": action, "monitor": monitor, "x": x, "y": y, **look}
    if action == "scroll":
        message["amount"] = amount or SCROLL_NOTCHES
    reply = ask(message, SECONDS_WITH_A_QUESTION_TO_THE_USER)
    return with_screenshots(f"ok, {action} at {monitor} ({x}, {y})", reply)


@tool(
    "Type text",
    "Type into the focused field.",
    Effect.MAY_BE_FINAL,
    text=Keystrokes(required=True),
    press_enter=Flag("Press Enter after it.", default=False),
    **LOOK_AFTER,
)
def type_text(text: str, press_enter: bool, **look: Any) -> Content:
    timeout = min(LONGEST_TYPING_SECONDS, SECONDS_WITH_A_QUESTION_TO_THE_USER + len(text) / TYPED_PER_SECOND)
    reply = ask({"cmd": "keys", "text": text, "press_enter": press_enter, **look}, timeout)
    return with_screenshots(f"ok, typed {len(text)} character(s){' + enter' if press_enter else ''}", reply)


@tool(
    "Press keys",
    "Press a key or combination in the focused window: 'enter', 'esc', 'ctrl+l', 'ctrl+shift+t', "
    "'pagedown', 'f5'.",
    Effect.MAY_BE_FINAL,
    combo=KeyCombination(required=True),
    **LOOK_AFTER,
)
def press_keys(combo: str, **look: Any) -> Content:
    reply = ask({"cmd": "keys", "combo": combo, **look}, SECONDS_WITH_A_QUESTION_TO_THE_USER)
    return with_screenshots(f"ok, pressed {combo}", reply)


def _control_line(control: dict[str, Any]) -> str:
    states = [state for state in CONTROL_STATES if control.get(state)]
    state = f" [{', '.join(states)}]" if states else ""
    if "monitor" in control:
        place = f"{control['monitor']} x={control['x']} y={control['y']}"
    else:
        place = "on a monitor you do not use"
    return f"- {control['role']}: {control['name'] or '(no name)'}{state} | {place}"
