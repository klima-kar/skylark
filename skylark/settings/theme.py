from PyQt6.QtCore import Qt
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlPropertyMap

LIGHT = {
    "background": "#F3F5FA",
    "panel": "#FFFFFF",
    "divider": "#E2E6F0",
    "field": "#F3F5FA",
    "text": "#151B34",
    "faintText": "#5C6582",
    "outline": "#7E87A3",
    "accent": "#B84432",
    "textOnAccent": "#FFFFFF",
    "primary": "#26326B",
    "textOnPrimary": "#FFFFFF",
    "hover": "#E9EDF6",
    "good": "#167A55",
    "warning": "#8F5500",
    "bad": "#C23B3B",
    "textOnBad": "#FFFFFF",
    "newCommand": "#0B7F69",
    "followUp": "#2A72C4",
    "working": "#7354D6",
}
DARK = {
    "background": "#10142A",
    "panel": "#181D38",
    "divider": "#2A3155",
    "field": "#10142A",
    "text": "#EEF0FA",
    "faintText": "#9DA6C8",
    "outline": "#626C96",
    "accent": "#F0866F",
    "textOnAccent": "#23100B",
    "primary": "#FFC08A",
    "textOnPrimary": "#2A1608",
    "hover": "#222849",
    "good": "#4CD3A0",
    "warning": "#FFB84D",
    "bad": "#FF8080",
    "textOnBad": "#2B0B0B",
    "newCommand": "#12A88C",
    "followUp": "#3E8FEA",
    "working": "#8B6FE8",
}


def system_theme() -> QQmlPropertyMap:
    theme = QQmlPropertyMap()
    hints = QGuiApplication.styleHints()

    def follow_the_system() -> None:
        theme.insert(DARK if hints.colorScheme() == Qt.ColorScheme.Dark else LIGHT)

    follow_the_system()
    hints.colorSchemeChanged.connect(follow_the_system)
    return theme
