from types import SimpleNamespace
from unittest import mock

from skylark.config import Config
from skylark.desktop.screens import Monitor, Screens

LEFT = Monitor("left", "DP-1", 0, 0, 3136, 1764)
RIGHT = Monitor("right", "DP-2", 3136, 0, 1568, 882)


def window(title="Notes", app="org.kde.kwrite", **fields) -> dict:
    place = {"x": 0, "y": 0, "w": 1000, "h": 800, "bx": 0, "by": 0, "screen": "DP-1", "pid": 7}
    states = {"active": True, "minimized": False, "maximized": False, "fullscreen": False}
    return {"id": title, "app": app, "cls": app, "title": title, **place, **states, **fields}


def control(name="OK", role="button", x=0, y=0, w=50, h=20, **flags) -> dict:
    return {"role": role, "name": name, "x": x, "y": y, "w": w, "h": h, **flags}


def screens(*positions: tuple[int, int] | None) -> Screens:
    with mock.patch("skylark.desktop.screens._connected_monitors", return_value=[LEFT, RIGHT]):
        return Screens(Config(), SimpleNamespace(cursor=mock.Mock(side_effect=[*positions])))
