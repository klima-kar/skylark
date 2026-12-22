import contextlib
import json
import os
import queue
import subprocess
import threading
from collections.abc import Iterable
from typing import IO

from skylark import paths
from skylark.desktop.overlay.protocol import SCREENS_VARIABLE, Message

LOG_FILE = paths.STATE_DIR / "overlay.log"
READY_TIMEOUT_SECONDS = 15.0
REPLY_TIMEOUT_SECONDS = 5.0
EXIT_TIMEOUT_SECONDS = 2.0


class OverlayError(Exception):
    pass


class OverlayClient:
    def __init__(self, screens: Iterable[str] = ()) -> None:
        self._screens = tuple(screens)
        self._lock = threading.RLock()
        self._server: _Server | None = None

    @property
    def alive(self) -> bool:
        server = self._server
        return server is not None and server.alive

    def start(self) -> None:
        with self._lock:
            self._running_server()

    def show(
        self, items: Iterable[Message], seconds: float = 8, replace: bool = True, tag: str = ""
    ) -> Message:
        return self.request(
            {"op": "show", "items": list(items), "seconds": seconds, "replace": replace, "tag": tag}
        )

    def clear(self, tag: str = "") -> Message:
        return self.request({"op": "clear", "tag": tag})

    def request(self, message: Message) -> Message:
        with self._lock:
            try:
                server = self._send_restarting_once(message)
                return self._reply_of(server)
            except OverlayError as error:
                return {"ok": False, "error": str(error)}

    def close(self) -> None:
        with self._lock:
            if self._server is not None:
                self._server.quit()
            self._discard_server()

    def _running_server(self) -> "_Server":
        if self._server is not None and self._server.alive:
            return self._server
        self._discard_server()
        server = _Server(self._screens)
        if not server.becomes_ready():
            server.kill()
            raise OverlayError(f"overlay process did not become ready (see {LOG_FILE})")
        self._server = server
        return server

    def _send_restarting_once(self, message: Message) -> "_Server":
        for _ in range(2):
            server = self._running_server()
            try:
                server.send(message)
            except OSError:
                self._discard_server()
            else:
                return server
        raise OverlayError("overlay process is not running")

    def _reply_of(self, server: "_Server") -> Message:
        reply = server.receive(REPLY_TIMEOUT_SECONDS)
        if reply is None:
            self._discard_server()
            raise OverlayError("overlay process did not answer")
        return reply

    def _discard_server(self) -> None:
        if self._server is not None:
            self._server.kill()
            self._server = None


def start_overlay(screens: Iterable[str]) -> OverlayClient:
    overlay = OverlayClient(screens)
    overlay.start()
    return overlay


class _Server:
    def __init__(self, screens: Iterable[str]) -> None:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        try:
            with LOG_FILE.open("ab") as log:
                self._process = subprocess.Popen(
                    [str(paths.LAUNCHER), "overlay-server"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=log,
                    env={**os.environ, SCREENS_VARIABLE: ",".join(screens)},
                )
        except OSError as error:
            raise OverlayError(f"overlay process did not start: {error}") from error
        self._messages: queue.Queue[Message | None] = queue.Queue()
        threading.Thread(target=self._read_messages, name="overlay-reader", daemon=True).start()

    @property
    def alive(self) -> bool:
        return self._process.poll() is None

    @property
    def _input(self) -> IO[bytes]:
        assert self._process.stdin is not None
        return self._process.stdin

    @property
    def _output(self) -> IO[bytes]:
        assert self._process.stdout is not None
        return self._process.stdout

    def becomes_ready(self) -> bool:
        message = self.receive(READY_TIMEOUT_SECONDS)
        return message is not None and message.get("event") == "ready"

    def send(self, message: Message) -> None:
        self._input.write((json.dumps(message, ensure_ascii=False) + "\n").encode())
        self._input.flush()

    def receive(self, timeout: float) -> Message | None:
        try:
            return self._messages.get(timeout=timeout)
        except queue.Empty:
            return None

    def quit(self) -> None:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            self.send({"op": "quit"})
            self._input.close()
            self._process.wait(EXIT_TIMEOUT_SECONDS)

    def kill(self) -> None:
        self._process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._process.wait(EXIT_TIMEOUT_SECONDS)
        for stream in (self._input, self._output):
            with contextlib.suppress(OSError):
                stream.close()

    def _read_messages(self) -> None:
        with contextlib.suppress(OSError, ValueError):
            for line in self._output:
                with contextlib.suppress(ValueError):
                    self._messages.put(json.loads(line))
        self._messages.put(None)
