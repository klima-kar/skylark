import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: group

    default property alias rows: column.data
    property string title: ""

    Layout.fillWidth: true
    spacing: 8

    Text {
        Layout.leftMargin: 2
        visible: !!group.title
        text: group.title
        color: theme.text
        font.pixelSize: 15
        font.weight: Font.DemiBold
    }

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: column.implicitHeight
        radius: 14
        color: theme.panel
        border.color: theme.divider

        ColumnLayout {
            id: column

            width: parent.width
            spacing: 0
        }
    }
}
