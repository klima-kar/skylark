import logging
import subprocess
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger("skylark")


def in_thread(work: Callable[..., Any], *arguments: Any, name: str | None = None) -> threading.Thread:
    thread = threading.Thread(target=work, args=arguments, daemon=True, name=name)
    thread.start()
    return thread


def launch(*command: str, new_session: bool = False) -> None:
    subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=new_session
    )


def in_background(name: str, task: Callable[[], object]) -> None:
    in_thread(_attempt, name, task, name=name)


def _attempt(name: str, task: Callable[[], object]) -> None:
    try:
        task()
    except Exception as error:
        log.warning("%s: %s", name, error)
