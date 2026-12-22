import contextlib
import json
import logging
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from skylark import paths
from skylark.assistant import t3
from skylark.config import Config

Result = subprocess.CompletedProcess[str]

LAST_THREAD_FILE = paths.STATE_DIR / "assistant.json"
SENT_CODES = (0, 2)
SHOW_SECONDS = 20
LIST_SECONDS = 10

log = logging.getLogger("skylark")


class SendError(Exception):
    def __init__(self, reason: str, detail: str, rejected_by_t3: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail
        self.rejected_by_t3 = rejected_by_t3


class Threads:
    def __init__(self, settings: Config) -> None:
        self._settings = settings
        self._lock = threading.Lock()
        self._started_but_not_written_down = 0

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
        return _reply(self._send("send", "--json", "--wait", thread, "-", text=text))

    def start(self, text: str) -> str:
        agent = ["--provider", self._settings.assistant_provider, "--model", self._settings.assistant_model]
        options = ["--json", "--wait", "--generate-title", *agent, *self._options()]
        with self._starting():
            result = self._send("start", *options, self._project, "-", text=text)
            if thread := _json_object(result.stdout).get("threadId"):
                _write_down(thread)
        return _reply(result)

    @property
    def _project(self) -> str:
        return str(Path(self._settings.assistant_project).expanduser())

    def _options(self) -> list[str]:
        chosen = [option for option in self._settings.assistant_options if "=" in option]
        return [argument for option in chosen for argument in ("--option", option)]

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
        command, environment = t3.command(self._settings)
        return subprocess.run(
            [*command, "thread", *arguments],
            input=text,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=environment,
            check=False,
        )


def _reply(result: Result) -> str:
    if result.returncode not in SENT_CODES:
        log.error("assistant: t3 failed: %s", result.stderr or result.stdout)
        last_line = _last_line(result)
        raise SendError(last_line or str(result.returncode), detail=last_line, rejected_by_t3=True)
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
