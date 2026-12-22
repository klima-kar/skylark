import logging
import sys
from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtQml import QQmlApplicationEngine
from PyQt6.QtQuickControls2 import QQuickStyle

from skylark import brand, client, i18n, languages, paths
from skylark.settings.backend import Backend

MAIN_QML = Path(__file__).with_name("qml") / "Main.qml"


def run(page: str = "") -> int:
    if _open_window_brought_to_front():
        return 0
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    application = QGuiApplication(sys.argv[:1])
    application.setApplicationName("skylark-settings")
    application.setApplicationDisplayName("")
    application.setDesktopFileName("skylark")
    application.setWindowIcon(QIcon(str(paths.LOGO)))
    engine, backend = open_window(page)
    if not engine.rootObjects():
        return 1
    code = application.exec()
    backend.shortcuts.record(False)
    del engine
    return code


def open_window(page: str = "") -> tuple[QQmlApplicationEngine, Backend]:
    QQuickStyle.setStyle("Basic")
    backend = Backend(page)
    engine = QQmlApplicationEngine()
    for name, part in vars(backend).items():
        engine.rootContext().setContextProperty(name, part)
    backend.settings.language_changed.connect(engine.retranslate)
    engine.load(QUrl.fromLocalFile(str(MAIN_QML)))
    return engine, backend


def _open_window_brought_to_front() -> bool:
    titles = {i18n.tr_in(code, "{name}: settings", name=brand.NAME) for code in languages.available()}
    reply = client.send({"cmd": "windows"}, timeout=3) or {}
    for window in reply.get("windows") or []:
        if window.get("title") in titles:
            client.send({"cmd": "window", "query": window["id"], "action": "focus"}, timeout=3)
            return True
    return False
