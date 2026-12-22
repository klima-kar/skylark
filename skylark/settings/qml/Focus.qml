import QtQuick

// The ring around what the keyboard is on.
Rectangle {
    property bool shown: false
    anchors.fill: parent
    anchors.margins: -3
    visible: shown
    color: "transparent"
    border.color: app.theme.accent
    border.width: 2
    radius: 12
}
