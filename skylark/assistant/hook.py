import contextlib
import json
import sys

from skylark.client import request

CONNECT_SECONDS = 1
USER_ANSWER_SECONDS = 50


def report() -> None:
    with contextlib.suppress(Exception):
        _pass_on(json.load(sys.stdin))


def _pass_on(event: dict) -> None:
    message = {
        "cmd": "hook",
        "event": event.get("hook_event_name"),
        "session": event.get("session_id"),
        "prompt": event.get("prompt"),
        "tool": event.get("tool_name"),
        "input": event.get("tool_input"),
    }
    reply = request(message, USER_ANSWER_SECONDS, CONNECT_SECONDS).get("reply")
    if reply:
        print(json.dumps(reply, ensure_ascii=False))
