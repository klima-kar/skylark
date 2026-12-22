import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from itertools import count
from typing import TYPE_CHECKING

from skylark.desktop import capture
from skylark.desktop.pen import Pen
from skylark.desktop.screens import Monitor, Screens, Spot
from skylark.paths import RUNTIME_DIR

if TYPE_CHECKING:
    from PIL.Image import Image

log = logging.getLogger("skylark.screenshots")

KEPT_FILES = 12
JPEG_QUALITY = 80
NOTE = "Coordinates for the other tools: pixels of this image + the monitor's name."


class Screenshots:
    def __init__(self, screens: Screens, pen: Pen) -> None:
        self._screens = screens
        self._pen = pen
        self._numbers = count(1)

    def take(self, which: str | None = "cursor", captured: Callable[[], None] = lambda: None) -> dict:
        started = time.monotonic()
        cursor = self._screens.cursor_spot()
        monitors = self._monitors(which, cursor)
        with self._pen.status_hidden():
            images = self._capture(monitors, cursor)
        captured()
        shots = _saved(monitors, images, next(self._numbers))
        _forget_old_files()
        names = "+".join(monitor.alias for monitor in monitors)
        log.info("screenshot %s in %.3f s", names, time.monotonic() - started)
        return {
            "ok": True,
            "shots": shots,
            "cursor": {"monitor": cursor.monitor.alias, "x": cursor.x, "y": cursor.y} if cursor else None,
            "note": NOTE,
        }

    def _monitors(self, which: str | None, cursor: Spot | None) -> list[Monitor]:
        if which in ("both", "all"):
            return list(self._screens.monitors.values())
        if which in ("cursor", "", None):
            return [cursor.monitor if cursor else self._screens.current()]
        return [self._screens.monitor(which)]

    def _capture(self, monitors: list[Monitor], cursor: Spot | None) -> "list[Image]":
        try:
            return [capture.with_kwin(monitor) for monitor in monitors]
        except Exception as error:
            log.warning("kwin screenshot fallback to spectacle: %s", error)
        only_the_current = cursor is not None and monitors == [cursor.monitor]
        return capture.with_spectacle(monitors, self._screens.desktop, only_the_current)


def _saved(monitors: list[Monitor], images: "list[Image]", number: int) -> list[dict]:
    with ThreadPoolExecutor(max_workers=max(1, len(monitors))) as pool:
        return list(pool.map(lambda monitor, image: _save(monitor, image, number), monitors, images))


def _save(monitor: Monitor, image: "Image", number: int) -> dict:
    from PIL.Image import Resampling

    path = RUNTIME_DIR / f"screen-{number}-{monitor.alias}.jpg"
    image.resize(monitor.image_size, Resampling.BILINEAR).save(path, quality=JPEG_QUALITY)
    width, height = monitor.image_size
    return {
        "monitor": monitor.alias,
        "name": monitor.name,
        "path": str(path),
        "width": width,
        "height": height,
    }


def _forget_old_files() -> None:
    files = sorted(RUNTIME_DIR.glob("screen-*.jpg"), key=lambda path: path.stat().st_mtime)
    for path in files[:-KEPT_FILES]:
        path.unlink(missing_ok=True)
