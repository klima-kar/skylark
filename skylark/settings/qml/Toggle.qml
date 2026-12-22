import QtQuick
import QtQuick.Templates as T

T.Switch {
    id: t
    property var theme: app.theme
    signal picked(bool on)
    implicitWidth: 44; implicitHeight: 26
    onToggled: picked(checked)
    indicator: Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: t.checked ? t.theme.accent : "transparent"
        border.color: t.checked ? t.theme.accent : t.theme.soft
        border.width: t.checked ? 0 : 1.5
        Behavior on color { ColorAnimation { duration: 140 } }
        Rectangle {
            width: t.checked ? 20 : 14; height: width; radius: width / 2
            anchors.verticalCenter: parent.verticalCenter
            x: t.checked ? parent.width - width - 3 : 6
            color: t.checked ? "white" : t.theme.soft
            Behavior on x { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            Behavior on width { NumberAnimation { duration: 140 } }
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Focus { shown: t.visualFocus; radius: 16 }
}
