import QtQuick
import QtQuick.Layouts

// A titled panel of settings, one under another, with hairlines between them.
ColumnLayout {
    id: g
    property var theme: app.theme
    property string title: ""
    default property alias rows: inner.data
    Layout.fillWidth: true
    spacing: 8
    Text {
        visible: !!g.title
        text: g.title; color: g.theme.ink
        font.pixelSize: 15; font.weight: Font.DemiBold
        Layout.leftMargin: 2
    }
    Rectangle {
        Layout.fillWidth: true
        implicitHeight: inner.implicitHeight
        radius: 14; color: g.theme.panel; border.color: g.theme.line
        ColumnLayout {
            id: inner
            width: parent.width
            spacing: 0
        }
    }
}
