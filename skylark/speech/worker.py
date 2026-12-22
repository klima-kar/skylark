import itertools
import json
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

from skylark import paths
from skylark.i18n import tr
from skylark.speech import container
from skylark.speech.launch import Launch

_ANSWER_TIMEOUT_SECONDS = 120
_QUIT_TIMEOUT_SECONDS = 5

Message = dict[str, Any]


class WorkerError(RuntimeError):
    pass


class Worker:
    def __init__(
        self, launch: Launch, on_ready: Callable[["Worker"], None], on_exit: Callable[["Worker"], None]
    ) -> None:
        self.device = launch.device
        self.model = launch.model
        self.ready = threading.Event()
        self.error: str | None = None
        self.load_seconds = 0.0
        self.pid: int | None = None
        self._in_container = launch.in_container
        self._on_ready = on_ready
        self._on_exit = on_exit
        self._answers: dict[int, Future[Message]] = {}
        self._numbers = itertools.count(1)
        self._sending = threading.Lock()
        self._log = paths.STATE_DIR / f"worker-{launch.device}.log"
        self._process = self._start(launch)
        threading.Thread(target=self._read, daemon=True, name=f"worker-{launch.device}").start()

    def transcribe(self, audio_file: str, context: str, assistant: bool) -> Message:
        number = next(self._numbers)
        answer: Future[Message] = Future()
        self._answers[number] = answer
        try:
            self._send({"id": number, "audio": audio_file, "context": context, "assistant": assistant})
        except OSError as error:
            del self._answers[number]
            raise WorkerError(
                tr(
                    "the speech engine ({where}) does not answer: {error}",
                    where=self.device.upper(),
                    error=error,
                )
            ) from error
        return self._result(answer)

    def stop(self) -> None:
        if self._process.poll() is None:
            self._quit()
        if self._in_container:
            container.remove(grace_seconds=2)

    def _start(self, launch: Launch) -> subprocess.Popen:
        paths.STATE_DIR.mkdir(parents=True, exist_ok=True)
        with self._log.open("w") as log:
            return subprocess.Popen(
                launch.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=log,
                text=True,
                bufsize=1,
                env=launch.environment,
            )

    def _send(self, message: Message) -> None:
        with self._sending:
            self._process.stdin.write(json.dumps(message, ensure_ascii=False) + "\n")
            self._process.stdin.flush()

    def _result(self, answer: Future[Message]) -> Message:
        try:
            message = answer.result(_ANSWER_TIMEOUT_SECONDS)
        except TimeoutError as error:
            raise WorkerError(
                tr(
                    "the speech engine ({where}) gave no answer in {seconds:.0f} s",
                    where=self.device.upper(),
                    seconds=_ANSWER_TIMEOUT_SECONDS,
                )
            ) from error
        if message.get("error"):
            raise WorkerError(message["error"])
        return message

    def _quit(self) -> None:
        try:
            self._send({"cmd": "quit"})
            self._process.wait(_QUIT_TIMEOUT_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            self._terminate()

    def _terminate(self) -> None:
        self._process.terminate()
        try:
            self._process.wait(_QUIT_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()

    def _read(self) -> None:
        for line in self._process.stdout:
            try:
                self._receive(json.loads(line))
            except json.JSONDecodeError:
                continue
        self._finish(self._process.wait())

    def _receive(self, message: Message) -> None:
        match message:
            case {"event": "ready"}:
                self.load_seconds = message.get("load_s") or 0.0
                self.pid = container.main_pid() if self._in_container else self._process.pid
                self.ready.set()
                self._on_ready(self)
            case {"event": "error"}:
                self.error = message.get("error")
            case {"id": number} if number in self._answers:
                self._answers.pop(number).set_result(message)

    def _finish(self, code: int) -> None:
        if not self.ready.is_set() and not self.error:
            self.error = self._last_words() or tr("the speech engine ended with code {code}", code=code)
        for answer in list(self._answers.values()):
            answer.set_result({"error": self.error or tr("the speech engine has stopped")})
        self._on_exit(self)

    def _last_words(self) -> str:
        lines = self._log.read_text(errors="replace").strip().splitlines()
        return lines[-1] if lines else ""
