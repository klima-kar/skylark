import QtQuick
import QtQuick.Templates as T

T.Button {
    id: b
    property var theme: app.theme
    property bool primary: false
    property bool quiet: false
    property bool danger: false
    implicitHeight: 36
    implicitWidth: label.implicitWidth + (quiet ? 20 : 30)
    opacity: enabled ? 1 : 0.45
    background: Rectangle {
        radius: 10
        color: b.primary ? b.theme.main : b.down ? b.theme.line : b.hovered ? b.theme.hover : b.quiet ? "transparent" : b.theme.panel
        border.width: b.primary || b.quiet ? 0 : 1
        border.color: b.theme.stroke
        opacity: !b.primary ? 1 : b.down ? 0.76 : b.hovered ? 0.88 : 1
    }
    contentItem: Text {
        id: label
        text: b.text
        color: b.primary ? b.theme.mainInk : b.danger ? b.theme.bad : b.theme.ink
        font.weight: b.primary ? Font.DemiBold : Font.Medium
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Focus { shown: b.visualFocus }
}
