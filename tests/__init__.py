import os
import tempfile
from pathlib import Path
from typing import NoReturn

import evdev

os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="skylark-tests-")

from skylark import paths


def _refuse(*_arguments: object, **_options: object) -> NoReturn:
    raise AssertionError("a test tried to press real keys or move the real mouse: use a fake device")


evdev.UInput.__init__ = _refuse
evdev.UInput.__del__ = lambda _device: None
paths.RUNTIME_DIR = Path(os.environ["XDG_RUNTIME_DIR"]) / "skylark"
paths.SOCKET = paths.RUNTIME_DIR / "skylark.sock"
