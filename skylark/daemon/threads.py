import contextlib
import json
import logging
import re
import subprocess
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any

from skylark import paths
from skylark.assistant import t3
from skylark.background import in_background
from skylark.config import Config
from skylark.daemon.session import Mode

Result = subprocess.CompletedProcess[str]
Process = subprocess.Popen[str]

LAST_THREAD_FILE = paths.STATE_DIR / "assistant.json"
SENT_CODES = (0, 2)
SHOW_SECONDS = 20
LIST_SECONDS = 10
USELESS_AFTER_SECONDS = 600
_GONE = re.compile(r"^Thread \S+ (is archived|was not found|is no longer available)", re.MULTILINE)

log = logging.getLogger("skylark")


class SendError(Exception):
    def __init__(self, reason: str, detail: str, rejected_by_t3: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail
        self.rejected_by_t3 = rejected_by_t3


class ThreadIsGone(SendError):
    pass


class Threads:
    def __init__(self, settings: Config) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._started_but_not_written_down = 0
        self._waiting = _Waiting()

    def expect(self, mode: Mode) -> None:
        in_background("t3", partial(self._start_ahead, mode))

    def close(self) -> None:
        self._waiting.forget()

    def ensure_installed(self) -> None:
        t3.command(self._settings)

    def last(self) -> str | None:
        newest = self._newest_in_t3() if self._started_but_not_written_down else None
        return newest or _last_written_down()

    def show(self, thread: str) -> dict[str, Any]:
        result = self._run("show", "--json", "--messages", "4", thread, timeout=SHOW_SECONDS)
        if result.returncode != 0:
            raise OSError(_last_line(result) or result.returncode)
        return json.loads(result.stdout)

    def continue_with(self, thread: str, text: str) -> str:
        return _reply(self._send(*_continuing(thread), text=text))

    def start(self, text: str) -> str:
        with self._starting():
            result = self._send(*self._starting_arguments(), text=text)
            if thread := _json_object(result.stdout).get("threadId"):
                _write_down(thread)
        return _reply(result)

    @property
    def _project(self) -> str:
        return str(Path(self._settings.assistant_project).expanduser())

    def _options(self) -> list[str]:
        chosen = [option for option in self._settings.assistant_options if "=" in option]
        return [argument for option in chosen for argument in ("--option", option)]

    def _starting_arguments(self) -> list[str]:
        agent = ["--provider", self._settings.assistant_provider, "--model", self._settings.assistant_model]
        return ["start", "--json", "--wait", "--generate-title", *agent, *self._options(), self._project, "-"]

    def _start_ahead(self, mode: Mode) -> None:
        thread = self.last() if mode is Mode.CONTINUE else None
        arguments = _continuing(thread) if thread else self._starting_arguments()
        process = self._waiting.replace(self._command(*arguments))
        time.sleep(USELESS_AFTER_SECONDS)
        self._waiting.forget(process)

    @contextlib.contextmanager
    def _starting(self) -> Iterator[None]:
        with self._lock:
            self._started_but_not_written_down += 1
        try:
            yield
        finally:
            with self._lock:
                self._started_but_not_written_down -= 1

    def _newest_in_t3(self) -> str | None:
        try:
            result = self._run("list", "--json", "--project", self._project, timeout=LIST_SECONDS)
            threads = json.loads(result.stdout) if result.returncode == 0 else []
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
        return threads[0].get("threadId") if isinstance(threads, list) and threads else None

    def _send(self, *arguments: str, text: str) -> Result:
        log.info("assistant: thread %s", " ".join(arguments))
        try:
            return self._run(*arguments, timeout=self._settings.tts_max_wait_minutes * 60, text=text)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SendError(str(error), detail=str(error)[:120]) from error

    def _run(self, *arguments: str, timeout: float, text: str | None = None) -> Result:
        command = self._command(*arguments)
        process = self._waiting.take(command) or command.start()
        with process:
            try:
                output, errors = process.communicate(text, timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                raise
        return Result(process.args, process.returncode, output, errors)

    def _command(self, *arguments: str) -> "_Command":
        command, environment = t3.command(self._settings)
        return _Command([*command, "thread", *arguments], environment)


@dataclass(frozen=True)
class _Command:
    arguments: list[str]
    environment: dict[str, str]

    def start(self) -> Process:
        pipe = subprocess.PIPE
        return subprocess.Popen(
            self.arguments, stdin=pipe, stdout=pipe, stderr=pipe, text=True, env=self.environment
        )


class _Waiting:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._command: _Command | None = None
        self._process: Process | None = None

    def replace(self, command: _Command) -> Process:
        with self._lock:
            if not self._fits(command):
                self._stop()
                self._command, self._process = command, command.start()
            return self._process

    def take(self, command: _Command) -> Process | None:
        with self._lock:
            if not self._fits(command):
                return None
            process, self._process = self._process, None
            return process

    def forget(self, process: Process | None = None) -> None:
        with self._lock:
            if process in (None, self._process):
                self._stop()

    def _fits(self, command: _Command) -> bool:
        return self._process is not None and command == self._command and self._process.poll() is None

    def _stop(self) -> None:
        process, self._process = self._process, None
        if process:
            process.kill()
            process.communicate()


def _continuing(thread: str) -> list[str]:
    return ["send", "--json", "--wait", thread, "-"]


def _reply(result: Result) -> str:
    if result.returncode not in SENT_CODES:
        log.error("assistant: t3 failed: %s", result.stderr or result.stdout)
        last_line = _last_line(result)
        kind = ThreadIsGone if _GONE.search(result.stderr) else SendError
        raise kind(last_line or str(result.returncode), detail=last_line, rejected_by_t3=True)
    return _json_object(result.stdout).get("reply") or ""


def _last_line(result: Result) -> str:
    lines = (result.stderr or result.stdout).strip().splitlines()
    return lines[-1] if lines else ""


def _json_object(text: str) -> dict[str, Any]:
    try:
        value = json.loads(text)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _last_written_down() -> str | None:
    try:
        return json.loads(LAST_THREAD_FILE.read_text()).get("thread_id")
    except (OSError, ValueError):
        return None


def _write_down(thread: str) -> None:
    LAST_THREAD_FILE.parent.mkdir(parents=True, exist_ok=True)
    LAST_THREAD_FILE.write_text(json.dumps({"thread_id": thread, "started": time.time()}))
