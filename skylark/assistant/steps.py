import re
from typing import Any

from skylark.i18n import tr

STEPS = {
    "screen_look": "Looking at the screen",
    "screen_show": "Drawing on the screen",
    "open_url": "Opening a page",
    "find_page": "Looking for a page",
    "window": "Arranging a window",
    "window_list": "Checking the windows",
    "open_app": "Opening",
    "act": "Clicking and typing",
    "pointer": "Clicking",
    "click_on": "Clicking",
    "controls": "Looking for a button",
    "type_text": "Typing",
    "press_keys": "Pressing",
    "sound": "Changing the sound",
    "voice": "Changing the voice",
    "confirm": "Asking you",
    "routine": "Routine",
    "remember": "Remembering",
    "remind": "Setting a reminder",
    "notify_when_done": "Watching the thread",
    "Bash": "Running a command",
    "Read": "Reading a file",
    "Grep": "Searching files",
    "Glob": "Looking for files",
    "Edit": "Changing a file",
    "Write": "Writing a file",
    "WebSearch": "Searching the web",
    "WebFetch": "Reading a page",
    "Agent": "Asking a stronger model",
    "Task": "Asking a stronger model",
    "t3_thread_launch": "Starting a thread",
    "t3_thread_send": "Writing to a thread",
    "t3_thread_search": "Looking for a thread",
    "t3_thread_list": "Looking for a thread",
    "t3_thread_read": "Reading a thread",
    "t3_thread_organize": "Tidying up the thread",
    "t3_project_list": "Looking for a project",
}
SILENT_TOOLS = {"speak", "screen_clear", "ToolSearch", "TodoWrite"}
SILENT_COMMANDS = {"cursor", "monitors"}
TOOL_OF_COMMAND = {
    "screen": "screen_look",
    "overlay": "screen_show",
    "windows": "window_list",
    "keys": "press_keys",
}
_TELLING_ARGUMENTS = (
    "name",
    "query",
    "app",
    "window",
    "url",
    "title",
    "description",
    "combo",
    "question",
    "text",
    "pattern",
)
_DETAIL_LENGTH = 70


def describe(tool: str, arguments: dict[str, Any]) -> str | None:
    name = tool.rsplit("__", 1)[-1]
    if name in SILENT_TOOLS:
        return None
    step = tr(STEPS.get(name, name.replace("_", " ")))
    detail = _detail(arguments)
    return f"{step}: {detail[:_DETAIL_LENGTH]}" if detail else step


def describe_command(command: str, message: dict[str, Any]) -> str | None:
    if command in SILENT_COMMANDS:
        return None
    window = message.get("query" if command == "window" else "window")
    return describe(TOOL_OF_COMMAND.get(command, command), {**message, "window": window})


def _detail(arguments: dict[str, Any]) -> str:
    values = (arguments.get(name) for name in _TELLING_ARGUMENTS)
    detail = next((value for value in values if isinstance(value, str) and value.strip()), "")
    return re.sub(r"^https?://(www\.)?", "", " ".join(detail.split()))
