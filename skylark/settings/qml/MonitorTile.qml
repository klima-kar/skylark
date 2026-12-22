import QtQuick

Rectangle {
    id: tile

    required property var monitor
    readonly property var chosen: settings.values.desk_screens
    readonly property bool seen: !chosen.length || chosen.includes(monitor.id)

    function toggle() {
        monitors.show(monitor.id, !seen);
    }

    radius: 10
    color: seen ? Qt.alpha(theme.primary, 0.13) : "transparent"
    border.color: seen ? theme.primary : theme.outline
    border.width: seen ? 2 : 1
    activeFocusOnTab: true
    Accessible.role: Accessible.CheckBox
    Accessible.name: monitor.label
    Accessible.checked: seen
    Keys.onReturnPressed: toggle()
    Keys.onSpacePressed: toggle()

    Column {
        anchors.centerIn: parent
        width: parent.width - 16
        spacing: 2

        CenteredText {
            width: parent.width
            text: tile.monitor.label
            color: tile.seen ? theme.text : theme.faintText
            font.weight: Font.DemiBold
        }

        CenteredText {
            width: parent.width
            text: (tile.seen ? qsTr("Seen") : qsTr("Not seen")) + " · " + tile.monitor.resolution
            color: theme.faintText
            font.pixelSize: 12
        }
    }

    FocusRing {
        shown: tile.activeFocus
    }

    PointingHand {}

    TapHandler {
        onTapped: tile.toggle()
    }
}
