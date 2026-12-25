import json
from typing import Any

from skylark.assistant.tools.exchange import ToolError, ask
from skylark.assistant.tools.parameters import AnyObject, Choice, Flag, ListOf, Number, Text
from skylark.assistant.tools.tool import Effect, tool

ROUTINE_SECONDS = 150
THREAD_LOOKUP_SECONDS = 30


@tool(
    "Remember",
    "Keep one fact for all future conversations: when the user asks to remember something, corrects how "
    "you should act, or explains a name. One self-contained sentence. Never passwords.",
    Effect.CAN_BE_UNDONE,
    text=Text(required=True),
    forget=Flag("Remove the facts that contain the text instead.", default=False),
)
def remember(text: str, forget: bool) -> str:
    removed = ask({"cmd": "remember", "text": text, "forget": forget}).get("removed")
    return f"ok, forgotten: {'; '.join(removed)}" if removed else "ok, remembered (new threads will know it)"


@tool(
    "Routines",
    "Named steps the user later starts by saying the name, without you. To change one: list, then save it "
    "again.",
    Effect.CAN_BE_UNDONE,
    op=Choice(options=("save", "run", "list", "delete"), required=True),
    name=Text("As the user will say it."),
    steps=ListOf(
        "{action: open_app, app, monitor, then: maximize|fullscreen|left_half|right_half}, "
        "{action: window, window, do, monitor}, {action: open_url, url}, {action: find_page, query}, "
        "{action: volume, level}, {action: say, text}, {action: keys, combo}, {action: type, text}, "
        "{action: click_on, name, window}, {action: wait, seconds}, "
        "{action: arrange, windows}: keep it as from_windows saved it",
        default=[],
        item=AnyObject(),
    ),
    from_windows=Flag("save: start with the windows open now, each in its place.", default=False),
)
def routine(op: str, name: str | None, steps: list[dict[str, Any]], from_windows: bool) -> str:
    if op != "list" and not name:
        raise ToolError("'name' is required")
    message = {"cmd": "routine", "op": op, "name": name, "steps": steps, "from_windows": from_windows}
    reply = ask(message, ROUTINE_SECONDS)
    match op:
        case "list":
            routines = reply.get("routines") or {}
            lines = [f"- {known}: {_as_json(saved)}" for known, saved in routines.items()]
            return "\n".join(lines) or "no routines yet"
        case "save":
            outcome = "replaced" if reply.get("replaced") else "saved"
            return f"ok, {outcome}; steps: {_as_json(reply.get('steps'))}"
        case _:
            return f"ok, {op} done"


@tool(
    "Remind",
    "Say something aloud and show it later, even after this conversation is over. Give seconds or at.",
    Effect.CAN_BE_UNDONE,
    text=Text("What to say then, in the user's language."),
    seconds=Number("From now.", minimum=1),
    at=Text("Local date and time: 2026-01-31T18:30."),
    cancel_all=Flag(default=False),
)
def remind(text: str | None, seconds: float | None, at: str | None, cancel_all: bool) -> str:
    if cancel_all:
        if (text, seconds, at) != (None, None, None):
            raise ToolError("'cancel_all' goes alone: it sets no reminder")
        return f"ok, cancelled {ask({'cmd': 'remind', 'cancel': True}).get('cancelled')}"
    if (seconds is None) == (at is None):
        raise ToolError("give either 'seconds' or 'at'")
    if not text:
        raise ToolError("'text' is required")
    reply = ask({"cmd": "remind", "text": text, "seconds": seconds, "at": at})
    return f"ok, will remind at {reply['at']}: the user does not see this, so speak the time"


@tool(
    "Notify when done",
    "Tell the user aloud when a T3 thread on this computer finishes or waits for an answer. Call it after "
    "sending work to a thread.",
    Effect.CAN_BE_UNDONE,
    thread_id=Text(required=True),
    title=Text("A short name to say, e.g. 'map export'."),
)
def notify_when_done(thread_id: str, title: str | None) -> str:
    reply = ask({"cmd": "notify_when_done", "thread": thread_id, "title": title}, THREAD_LOOKUP_SECONDS)
    return f"ok, the user will hear when “{reply['title']}” is done; you may promise that"


def _as_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
