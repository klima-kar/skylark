import QtQuick
import QtQuick.Layouts

// One setting: its name, a line of explanation, the control on the right (or below when `below`).
Item {
    id: r
    property var theme: app.theme
    property string title: ""
    property string note: ""
    property bool below: false
    property bool bad: false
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
        columns: r.below ? 1 : 2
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
        }
        Item {
            id: slot
            Layout.alignment: r.below ? Qt.AlignLeft : Qt.AlignRight | Qt.AlignVCenter
            Layout.fillWidth: r.below
            implicitWidth: childrenRect.width
            implicitHeight: childrenRect.height
        }
    }
}
