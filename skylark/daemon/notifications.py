import subprocess
from collections.abc import Mapping

from skylark.brand import ICON, NAME
from skylark.daemon.background import launch

EXPIRY_GRACE_SECONDS = 0.5


def urgent(title: str, text: str, icon: str) -> None:
    launch("notify-send", "-a", NAME, "-u", "critical", "-i", icon, title, text)


def ask(title: str, text: str, buttons: Mapping[str, str], seconds: float) -> str | None:
    command = ["notify-send", "-a", NAME, "-i", ICON, "-p", "-t", str(int(seconds * 1000))]
    for key, label in buttons.items():
        command += ["-A", f"{key}={label}"]
    try:
        process = subprocess.Popen([*command, title, text], stdout=subprocess.PIPE, text=True)
    except OSError:
        return None
    notification = process.stdout.readline().strip() if process.stdout else ""
    try:
        chosen, _ = process.communicate(timeout=seconds + EXPIRY_GRACE_SECONDS)
        return chosen.strip() or None
    except subprocess.TimeoutExpired:
        process.kill()
        _close_what_plasma_would_keep(notification)
        return None


def _close_what_plasma_would_keep(notification: str) -> None:
    if not notification.isdigit():
        return
    service, path = "org.freedesktop.Notifications", "/org/freedesktop/Notifications"
    method = f"{service}.CloseNotification"
    command = ["gdbus", "call", "--session", "--dest", service, "--object-path", path, "--method", method]
    subprocess.run([*command, notification], capture_output=True, check=False)
