import _socket
import os
import sys
import time

BUTTONS = ("press", "release", "toggle", "cancel", "stop")
CONNECT_SECONDS = 1
ANSWER_SECONDS = 2
USER_ANSWER_SECONDS = 50


def delivered(arguments: list[str]) -> bool:
    match arguments:
        case [button] if button in BUTTONS:
            return (
                _ask(b'{"cmd": "%s", "t": %f}' % (button.encode(), time.time()), ANSWER_SECONDS) is not None
            )
        case ["hook"]:
            report_event()
            return True
    return False


def report_event() -> None:
    event = sys.stdin.buffer.read().replace(b"\n", b" ")
    answer = _ask(b'{"cmd": "hook", "event": %s}' % event, USER_ANSWER_SECONDS)
    if answer and b'"reply": {}' not in answer:
        _print_reply(answer)


def socket_path() -> str:
    return f"{os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'}/skylark/skylark.sock"


def _ask(line: bytes, seconds: float) -> bytes | None:
    connection = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    try:
        connection.settimeout(CONNECT_SECONDS)
        connection.connect(socket_path())
        connection.settimeout(seconds)
        connection.sendall(line + b"\n")
        return b"".join(iter(lambda: connection.recv(65536), b""))
    except OSError:
        return None
    finally:
        connection.close()


def _print_reply(answer: bytes) -> None:
    import json

    if reply := json.loads(answer).get("reply"):
        print(json.dumps(reply, ensure_ascii=False))
