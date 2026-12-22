from typing import Any

from skylark.assistant.tools.exchange import ANSWER_SECONDS, Content, ask, with_screenshots
from skylark.assistant.tools.looking import LOOK_AFTER
from skylark.assistant.tools.parameters import Choice, Flag, Monitor, Text
from skylark.assistant.tools.tool import Effect, tool

START_SECONDS = ANSWER_SECONDS + 10
ACTIONS = (
    "focus",
    "move",
    "maximize",
    "restore",
    "minimize",
    "fullscreen",
    "left_half",
    "right_half",
    "close",
)


@tool(
    "List windows",
    "The open windows, topmost first: application, title, place, state, id.",
    Effect.ONLY_READS,
)
def window_list() -> str:
    windows = ask({"cmd": "windows"}).get("windows") or []
    return (
        "\n".join(["open windows, topmost first:", *map(window_line, windows)])
        if windows
        else "no open windows"
    )


@tool(
    "Control a window",
    "Bring an open window to the front and do something with it; returns its state afterwards. No "
    "window_list or screenshot needed first. 'On the left screen' = move with monitor left; the halves "
    "only when they say half. Never drag windows with the mouse or script the window manager.",
    Effect.CAN_BE_UNDONE,
    window=Text("Application, words of the title, an id from window_list, or 'active'.", required=True),
    action=Choice(options=ACTIONS, default="focus"),
    monitor=Monitor("Where to put it, with any action."),
    **LOOK_AFTER,
)
def window(window: str, action: str, monitor: str | None, **look: Any) -> Content:
    reply = ask({"cmd": "window", "query": window, "action": action, "monitor": monitor, **look})
    lines = _result(action, reply.get("window"))
    if others := reply.get("others"):
        lines += [
            "other windows that matched (use the id if you meant one of them):",
            *map(window_line, others),
        ]
    return with_screenshots("\n".join(lines), reply)


@tool(
    "Open an application",
    "Show an installed application by name, in the user's language too ('Steam', 'calculator'): its window "
    "comes to the front, or it is started. Use it instead of the application menu or a shell command.",
    Effect.CAN_BE_UNDONE,
    app=Text(required=True),
    monitor=Monitor("Where to put it."),
    new_window=Flag("Start another one even if it runs.", default=False),
    **LOOK_AFTER,
)
def open_app(app: str, monitor: str | None, new_window: bool, **look: Any) -> Content:
    message = {"cmd": "open_app", "query": app, "monitor": monitor, "new": new_window, **look}
    reply = ask(message, START_SECONDS)
    how = "was already running, now in front" if reply.get("was_running") else "started"
    lines = [f"ok, {reply['app']} {how}", _shown_window(reply.get("window"), bool(monitor))]
    if reply.get("similar"):
        lines.append(f"similar applications: {', '.join(reply['similar'])}")
    return with_screenshots("\n".join(lines), reply)


def window_line(window: dict[str, Any]) -> str:
    place = f" x={window['x']} y={window['y']} {window['w']}x{window['h']}" if "x" in window else ""
    state = f" [{', '.join(window['state'])}]" if window.get("state") else ""
    return f"- {window['app']}: {window['title']} | {window['monitor']}{place}{state} | id {window['id']}"


def _result(action: str, window: dict[str, Any] | None) -> list[str]:
    if not window:
        return [f"ok, {action}: the window is gone"]
    if action == "close":
        outcome = "asked it to close, but it is still open (it may be asking about unsaved work):"
    else:
        outcome = f"ok, {action}. The window now:"
    return [outcome, window_line(window)]


def _shown_window(window: dict[str, Any] | None, should_move: bool) -> str:
    if window:
        return window_line(window)
    move = ", and move it then" if should_move else ""
    return f"its window has not appeared yet (slow start): check window_list before saying it is open{move}"
