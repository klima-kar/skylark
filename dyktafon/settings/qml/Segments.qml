import QtQuick
import QtQuick.Templates as T

// Two to four choices side by side.
Rectangle {
    id: s
    property var theme: app.theme
    property var options: []
    property string value: ""
    signal picked(string id)
    implicitWidth: row.implicitWidth + 6; implicitHeight: 36
    radius: 10; color: theme.field; border.color: theme.stroke
    Row {
        id: row
        x: 3; y: 3; height: parent.height - 6
        Repeater {
            model: s.options
            T.Button {
                id: b
                required property var modelData
                readonly property bool on: modelData.id === s.value
                height: row.height; width: t.implicitWidth + 24
                onClicked: if (!on) s.picked(modelData.id)
                background: Rectangle { radius: 8; color: b.on ? s.theme.main : b.hovered ? s.theme.hover : "transparent" }
                contentItem: Text {
                    id: t
                    text: b.modelData.label; color: b.on ? s.theme.mainInk : s.theme.ink
                    font.weight: b.on ? Font.DemiBold : Font.Normal
                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                Focus { shown: b.visualFocus }
            }
        }
    }
}
