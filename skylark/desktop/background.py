import logging
import threading
from collections.abc import Callable

log = logging.getLogger("skylark.desktop")


def in_background(name: str, task: Callable[[], object]) -> None:
    threading.Thread(target=attempt, args=(name, task), daemon=True, name=name).start()


def attempt(name: str, task: Callable[[], object]) -> None:
    try:
        task()
    except Exception as error:
        log.warning("%s: %s", name, error)
