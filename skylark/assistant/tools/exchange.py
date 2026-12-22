import base64
from pathlib import Path
from typing import Any

from skylark import client

Message = dict[str, Any]
Content = list[dict[str, Any]]

ANSWER_SECONDS = 15.0
IMAGE_TYPES = {".png": "image/png", ".webp": "image/webp"}
COORDINATES_NOTE = (
    "All coordinates for screen_show/pointer/act are pixels of these images "
    "(x right, y down, origin top-left) plus the monitor name."
)


class ToolError(Exception):
    pass


def ask(message: Message, timeout: float = ANSWER_SECONDS) -> Message:
    given = {name: value for name, value in message.items() if value is not None}
    try:
        reply = client.request(given, timeout)
    except client.Unreachable as error:
        raise ToolError(str(error)) from error
    if not reply.get("ok"):
        raise ToolError(str(reply.get("error") or "skylark daemon reported a failure"))
    return reply


def as_text(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


def with_screenshots(text: str, reply: Message) -> Content:
    return [as_text(text), *screenshots(reply)]


def screenshots(reply: Message) -> Content:
    shots = reply.get("shots")
    if not shots:
        return []
    images = [part for shot in shots for part in (as_text(f"[{shot.get('monitor')} monitor]"), _image(shot))]
    lines = [*map(_size, shots), _cursor(reply.get("cursor")), reply.get("note"), COORDINATES_NOTE]
    return [*images, as_text("\n".join(str(line) for line in lines if line))]


def _size(shot: Message) -> str:
    size = f"{shot.get('width')}x{shot.get('height')} px"
    return f"{shot.get('monitor')} monitor ({shot.get('name', '?')}): image {size}"


def _image(shot: Message) -> dict[str, str]:
    path = Path(shot.get("path") or "")
    try:
        image = path.read_bytes()
    except OSError as error:
        raise ToolError(f"cannot read screenshot '{path}': {error.strerror or error}") from error
    kind = IMAGE_TYPES.get(path.suffix.lower(), "image/jpeg")
    return {"type": "image", "data": base64.b64encode(image).decode("ascii"), "mimeType": kind}


def _cursor(cursor: Message | None) -> str:
    if not cursor or not cursor.get("monitor"):
        return "mouse cursor: on a screen the assistant does not see"
    return f"mouse cursor: {cursor['monitor']} monitor at x={cursor.get('x')}, y={cursor.get('y')}"
