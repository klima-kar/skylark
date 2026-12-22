import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtDBus import QDBusConnection, QDBusMessage, QDBusUnixFileDescriptor

from skylark.desktop.errors import DeskError
from skylark.desktop.screens import Bounds, Monitor
from skylark.paths import RUNTIME_DIR

if TYPE_CHECKING:
    from PIL.Image import Image

_PILLOW_MODE_AND_RAW_MODE_OF_QIMAGE_FORMAT = {
    4: ("RGB", "BGRX"),
    5: ("RGBA", "BGRA"),
    6: ("RGBA", "BGRA"),
    13: ("RGB", "RGB"),
    16: ("RGB", "RGBX"),
    17: ("RGBA", "RGBA"),
    18: ("RGBA", "RGBA"),
}
_SCREENSHOT = ("org.kde.KWin", "/org/kde/KWin/ScreenShot2", "org.kde.KWin.ScreenShot2", "CaptureScreen")
_one_at_a_time = threading.Lock()


def with_kwin(monitor: Monitor) -> "Image":
    from PIL import Image

    description, pixels = _pixels_from_kwin(monitor.name)
    size = int(description["width"]), int(description["height"])
    stride, format_number = int(description["stride"]), int(description["format"])
    modes = _PILLOW_MODE_AND_RAW_MODE_OF_QIMAGE_FORMAT.get(format_number)
    expected = stride * size[1]
    if modes is None or len(pixels) < expected:
        raise DeskError(
            f"kwin ScreenShot2: unsupported format {format_number} or short read ({len(pixels)} < {expected})"
        )
    mode, raw_mode = modes
    image = Image.frombuffer(mode, size, pixels, "raw", raw_mode, stride, 1)
    return image if image.mode == "RGB" else image.convert("RGB")


def with_spectacle(monitors: list[Monitor], desktop: Bounds, only_the_current: bool) -> "list[Image]":
    image = _spectacle("-m" if only_the_current else "-f")
    if only_the_current:
        return [image]
    scale = image.width / (desktop.right - desktop.left)
    return [_cut_out(image, monitor, desktop, scale) for monitor in monitors]


def _pixels_from_kwin(screen: str) -> tuple[dict, bytes]:
    read_end, write_end = os.pipe()
    received = bytearray()
    reader = threading.Thread(target=_read_to_the_end, args=(read_end, received), daemon=True)
    reader.start()
    with _one_at_a_time:
        reply = _capture_into(write_end, screen)
    reader.join(timeout=3.0)
    if reply.type() != QDBusMessage.MessageType.ReplyMessage or not reply.arguments():
        raise DeskError(f"kwin ScreenShot2: {reply.errorMessage() or 'no reply'}")
    return reply.arguments()[0], bytes(received)


def _capture_into(write_end: int, screen: str) -> QDBusMessage:
    bus = QDBusConnection.sessionBus()
    message = QDBusMessage.createMethodCall(*_SCREENSHOT)
    options = {"include-cursor": True, "native-resolution": False}
    try:
        message.setArguments([screen, options, QDBusUnixFileDescriptor(write_end)])
    finally:
        os.close(write_end)
    return bus.call(message)


def _read_to_the_end(read_end: int, received: bytearray) -> None:
    with os.fdopen(read_end, "rb", buffering=0) as pipe:
        while chunk := pipe.read(1 << 20):
            received.extend(chunk)


def _spectacle(area: str) -> "Image":
    from PIL import Image

    with tempfile.TemporaryDirectory(dir=RUNTIME_DIR) as folder:
        uncompressed = Path(folder) / "shot.bmp"
        command = ["spectacle", "-b", "-n", area, "-o", str(uncompressed)]
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
        if result.returncode != 0 or not uncompressed.exists():
            reason = (result.stderr or result.stdout).strip()[:200] or result.returncode
            raise DeskError(f"spectacle: {reason}")
        with Image.open(uncompressed) as image:
            return image.convert("RGB")


def _cut_out(image: "Image", monitor: Monitor, desktop: Bounds, scale: float) -> "Image":
    left, top = monitor.x - desktop.left, monitor.y - desktop.top
    corners = (left, top, left + monitor.w, top + monitor.h)
    return image.crop(tuple(round(corner * scale) for corner in corners))
