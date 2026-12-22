import QtQuick
import QtQuick.Layouts

// One setting: its name, a line of explanation, the control on the right (below when `below`, or when it
// would leave the text too little room).
Item {
    id: r
    property var theme: app.theme
    property string title: ""
    property string note: ""
    property string code: ""  // something to copy: a command
    property bool below: false
    property bool bad: false
    readonly property bool stacked: below || slot.childrenRect.width > (width - 36) * 0.56
    default property alias control: slot.data
    Layout.fillWidth: true
    implicitHeight: grid.implicitHeight + 28
    // The first row of a panel has nothing to be parted from.
    Rectangle {
        width: parent.width - 36; x: 18; height: 1; color: r.theme.line
        visible: r.y > 1
    }
    GridLayout {
        id: grid
        x: 18; y: 14; width: parent.width - 36
        columns: r.stacked ? 1 : 2
        columnSpacing: 24; rowSpacing: 10
        ColumnLayout {
            Layout.fillWidth: true
            visible: !!r.title || !!r.note
            spacing: 3
            Text {
                Layout.fillWidth: true; visible: !!r.title
                text: r.title; color: r.theme.ink; font.weight: Font.Medium; wrapMode: Text.WordWrap; textFormat: Text.PlainText
            }
            Text {
                Layout.fillWidth: true; visible: !!r.note
                text: r.note; color: r.bad ? r.theme.bad : r.theme.soft
                font.pixelSize: 13; lineHeight: 1.15; wrapMode: Text.WordWrap; textFormat: Text.PlainText
            }
            Loader {
                Layout.fillWidth: true; Layout.topMargin: 6
                active: !!r.code; visible: active
                sourceComponent: RowLayout {
                    spacing: 8
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: Math.max(36, line.implicitHeight + 16); radius: 8; color: r.theme.field
                        TextEdit {
                            id: line
                            x: 12; width: parent.width - 24; anchors.verticalCenter: parent.verticalCenter
                            // A command starts with a small letter or a dot; "System Settings → …" is a way, not a command.
                            font.family: /^[a-z.~\/]/.test(r.code) ? app.mono : Qt.application.font.family
                            font.pixelSize: 13; text: r.code; color: r.theme.ink; wrapMode: Text.Wrap; textFormat: Text.PlainText
                            readOnly: true; selectByMouse: true; selectionColor: r.theme.accent; selectedTextColor: r.theme.accentInk
                        }
                    }
                    Btn { text: qsTr("Copy"); onClicked: app.copy(r.code) }
                }
            }
        }
        Item {
            id: slot
            Layout.alignment: r.stacked ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
            Layout.fillWidth: r.stacked
            visible: children.length > 0
            implicitWidth: childrenRect.width
            implicitHeight: childrenRect.height
        }
    }
}
