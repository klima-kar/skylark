import contextlib
import json
import logging
import socket

from skylark import paths
from skylark.daemon.background import in_thread
from skylark.daemon.messages import Handler, Message

WAITING_CONNECTIONS = 8

log = logging.getLogger("skylark")


class Server:
    def __init__(self, answer: Handler) -> None:
        self._answer = answer

    def start(self) -> None:
        paths.RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        paths.SOCKET.unlink(missing_ok=True)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(paths.SOCKET))
        paths.SOCKET.chmod(0o600)
        listener.listen(WAITING_CONNECTIONS)
        in_thread(self._accept, listener, name="socket")
        log.info("skylark ready (socket %s)", paths.SOCKET)

    def close(self) -> None:
        paths.SOCKET.unlink(missing_ok=True)

    def _accept(self, listener: socket.socket) -> None:
        while True:
            connection, _ = listener.accept()
            in_thread(self._serve_even_while_others_wait_for_the_user, connection, name="conn")

    def _serve_even_while_others_wait_for_the_user(self, connection: socket.socket) -> None:
        with connection:
            message = _read(connection)
            if message is None:
                return
            line = json.dumps(self._answer(message), ensure_ascii=False) + "\n"
            with contextlib.suppress(OSError):
                connection.sendall(line.encode())


def _read(connection: socket.socket) -> Message | None:
    try:
        message = json.loads(connection.makefile("r").readline())
    except (OSError, ValueError):
        return None
    return message if isinstance(message, dict) else None
