import json
import logging
import sys
import threading
from typing import Any

from skylark import paths
from skylark.assistant import tools
from skylark.assistant.tools.exchange import as_text

log = logging.getLogger("skylark.mcp")

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER = {"name": "skylark", "version": "1.0"}
INSTRUCTIONS = (
    "The user's desktop, for their voice assistant. Pages: find_page, open_url. Windows: window, open_app. "
    "Click by name with click_on; several steps go into one act. Most tools take look_after for a "
    "screenshot in the same result. speak is the ONLY way the user hears you; stay silent when they can "
    "see the result. The daemon itself asks the user before a click or Enter that sends, buys or deletes; "
    "confirm asks about the rest."
)
FINISH_SECONDS = 60

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

Json = dict[str, Any]

_output = threading.Lock()


class ProtocolError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code = code


def serve() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(name)s %(levelname)s %(message)s")
    log.info("started (socket %s)", paths.SOCKET)
    calls: list[threading.Thread] = []
    for line in sys.stdin.buffer:
        if not line.strip():
            continue
        try:
            message = json.loads(line.decode("utf-8"))
        except ValueError:
            _send(_failure(None, PARSE_ERROR, "Parse error"))
            continue
        if _may_block(message):
            call = threading.Thread(target=_respond, args=(message,), daemon=True)
            call.start()
            calls = [running for running in calls if running.is_alive()] + [call]
        else:
            _respond(message)
    for call in calls:
        call.join(FINISH_SECONDS)
    log.info("stdin closed, exiting")


def _may_block(message: Any) -> bool:
    return isinstance(message, dict) and message.get("method") == "tools/call" and "id" in message


def _respond(message: Any) -> None:
    is_batch = isinstance(message, list) and message
    reply = _answers(message) if is_batch else _answer(message)
    if reply:
        _send(reply)


def _send(reply: Json | list[Json]) -> None:
    line = json.dumps(reply, separators=(",", ":")) + "\n"
    with _output:
        sys.stdout.buffer.write(line.encode("ascii"))
        sys.stdout.buffer.flush()


def _answers(batch: list[Any]) -> list[Json]:
    return [answer for answer in map(_answer, batch) if answer is not None]


def _answer(message: Any) -> Json | None:
    if not isinstance(message, dict):
        return _failure(None, INVALID_REQUEST, "Invalid Request")
    identifier = message.get("id")
    if message.get("jsonrpc") != "2.0":
        return _failure(identifier, INVALID_REQUEST, "Invalid Request")
    is_notification = "id" not in message
    is_response = message.get("method") is None
    if is_notification or is_response:
        return None
    try:
        return {"jsonrpc": "2.0", "id": identifier, "result": _result(message)}
    except ProtocolError as error:
        return _failure(identifier, error.code, str(error))
    except Exception as error:
        log.exception("request %s failed", message["method"])
        return _failure(identifier, INTERNAL_ERROR, f"Internal error: {error}")


def _failure(identifier: Any, code: int, message: str) -> Json:
    return {"jsonrpc": "2.0", "id": identifier, "error": {"code": code, "message": message}}


def _result(message: Json) -> Json:
    method = message["method"]
    if not isinstance(method, str):
        raise ProtocolError(INVALID_REQUEST, "Invalid Request")
    params = _object(message, "params", "params must be an object")
    match method:
        case "initialize":
            return _introduction(params.get("protocolVersion"))
        case "ping":
            return {}
        case "tools/list":
            return {"tools": tools.definitions()}
        case "tools/call":
            return _call(params)
        case _:
            raise ProtocolError(METHOD_NOT_FOUND, f"Method not found: {method}")


def _object(holder: Json, key: str, complaint: str) -> Json:
    value = holder.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ProtocolError(INVALID_PARAMS, complaint)
    return value


def _introduction(wanted_version: Any) -> Json:
    return {
        "protocolVersion": wanted_version if wanted_version in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
        "capabilities": {"tools": {}},
        "serverInfo": SERVER,
        "instructions": INSTRUCTIONS,
    }


def _call(params: Json) -> Json:
    name = params.get("name")
    if not isinstance(name, str):
        raise ProtocolError(INVALID_PARAMS, "tools/call needs a string 'name'")
    if name not in tools.TOOLS:
        raise ProtocolError(INVALID_PARAMS, f"Unknown tool: {name}")
    arguments = _object(params, "arguments", "'arguments' must be an object")
    try:
        return {"content": tools.TOOLS[name].call(arguments), "isError": False}
    except tools.ToolError as error:
        return _tool_failure(str(error))
    except Exception as error:
        log.exception("tool %s failed", name)
        return _tool_failure(f"internal failure in {name}: {type(error).__name__}: {error}")


def _tool_failure(reason: str) -> Json:
    return {"content": [as_text(f"error: {reason}")], "isError": True}
