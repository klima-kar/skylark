import QtQuick
import QtQuick.Layouts

Item {
    id: setting

    default property alias control: slot.data
    property string title: ""
    property string note: ""
    property string command: ""
    property bool failed: false
    property bool controlBelow: false
    readonly property bool controlTooWide: slot.childrenRect.width > grid.width * 0.56
    readonly property bool stacked: controlBelow || controlTooWide
    readonly property bool firstInGroup: y <= 1

    Layout.fillWidth: true
    implicitHeight: grid.implicitHeight + 28

    Rectangle {
        x: 18
        width: grid.width
        height: 1
        visible: !setting.firstInGroup
        color: theme.divider
    }

    GridLayout {
        id: grid

        x: 18
        y: 14
        width: parent.width - 36
        columns: setting.stacked ? 1 : 2
        columnSpacing: 24
        rowSpacing: 10

        ColumnLayout {
            Layout.fillWidth: true
            visible: !!setting.title || !!setting.note
            spacing: 3

            WrappedText {
                visible: !!setting.title
                text: setting.title
                textFormat: Text.PlainText
                font.weight: Font.Medium
            }

            WrappedText {
                visible: !!setting.note
                text: setting.note
                textFormat: Text.PlainText
                color: setting.failed ? theme.bad : theme.faintText
                font.pixelSize: 13
                lineHeight: 1.15
            }

            Loader {
                Layout.fillWidth: true
                Layout.topMargin: 6
                active: !!setting.command
                visible: active

                sourceComponent: CopyableCommand {
                    command: setting.command
                }
            }
        }

        Item {
            id: slot

            Layout.alignment: setting.stacked ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
            Layout.fillWidth: setting.stacked
            implicitWidth: childrenRect.width
            implicitHeight: childrenRect.height
            visible: children.length > 0
        }
    }
}
