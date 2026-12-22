from PyQt6.QtCore import QObject, pyqtSignal


class Events(QObject):
    changed = pyqtSignal()
    notice = pyqtSignal(str, str)
    failed = pyqtSignal(str)
