import json
import socket
from typing import Any

from skylark import paths

Message = dict[str, Any]


class Unreachable(Exception):
    pass


def request(message: Message, timeout: float = 2.0, connect_timeout: float | None = None) -> Message:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        try:
            connection.settimeout(connect_timeout or timeout)
            connection.connect(str(paths.SOCKET))
            connection.settimeout(timeout)
            connection.sendall((json.dumps(message, ensure_ascii=False) + "\n").encode())
            reply = json.loads(connection.makefile("rb").readline())
        except (FileNotFoundError, ConnectionRefusedError) as error:
            raise Unreachable("skylark daemon is not running") from error
        except TimeoutError as error:
            raise Unreachable(f"skylark daemon did not answer within {timeout:g} s") from error
        except OSError as error:
            raise Unreachable(f"cannot talk to the skylark daemon: {error}") from error
        except ValueError as error:
            raise Unreachable("skylark daemon sent an invalid reply") from error
    if not isinstance(reply, dict):
        raise Unreachable("skylark daemon sent an invalid reply")
    return reply


def send(message: Message, timeout: float = 2.0) -> Message | None:
    try:
        return request(message, timeout)
    except Unreachable:
        return None
