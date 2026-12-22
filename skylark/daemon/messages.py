from collections.abc import Callable
from typing import Any

Message = dict[str, Any]
Reply = dict[str, Any]
Handler = Callable[[Message], Reply]


def failure(error: object) -> Reply:
    return {"ok": False, "error": str(error)}


def text(message: Message, name: str, default: str = "") -> str:
    return str(message.get(name) or default)
