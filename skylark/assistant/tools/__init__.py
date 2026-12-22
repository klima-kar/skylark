import contextlib
from typing import Any

from skylark.assistant.tools import hands, keeping, monitors, pages, screen, sound, talk, windows
from skylark.assistant.tools.exchange import ToolError
from skylark.assistant.tools.tool import Tool

__all__ = ["TOOLS", "ToolError", "definitions"]

_SUBJECTS = (screen, pages, windows, hands, sound, keeping, talk)

TOOLS = {
    member.name: member
    for subject in _SUBJECTS
    for member in vars(subject).values()
    if isinstance(member, Tool)
}


def definitions() -> list[dict[str, Any]]:
    with contextlib.suppress(ToolError):
        monitors.refresh()
    return [tool.definition() for tool in TOOLS.values()]
