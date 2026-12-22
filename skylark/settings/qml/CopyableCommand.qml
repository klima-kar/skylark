import QtQuick
import QtQuick.Layouts

RowLayout {
    id: row

    property string command: ""
    readonly property bool runsInTerminal: /^[a-z.~\/]/.test(command)

    spacing: 8

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: Math.max(36, line.implicitHeight + 16)
        radius: 8
        color: theme.field

        TextEdit {
            id: line

            anchors.verticalCenter: parent.verticalCenter
            x: 12
            width: parent.width - 24
            text: row.command
            textFormat: Text.PlainText
            color: theme.text
            font.family: row.runsInTerminal ? app.fixedWidthFont : Qt.application.font.family
            font.pixelSize: 13
            wrapMode: Text.Wrap
            readOnly: true
            selectByMouse: true
            selectionColor: theme.accent
            selectedTextColor: theme.textOnAccent
        }
    }

    ActionButton {
        text: qsTr("Copy")
        onClicked: app.copy(row.command)
    }
}
