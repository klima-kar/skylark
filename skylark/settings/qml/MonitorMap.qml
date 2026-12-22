import QtQuick

Item {
    id: map

    readonly property real leftEdge: Math.min(...monitors.all.map(monitor => monitor.x))
    readonly property real topEdge: Math.min(...monitors.all.map(monitor => monitor.y))
    readonly property real deskWidth: Math.max(...monitors.all.map(monitor => monitor.x + monitor.width)) - leftEdge
    readonly property real deskHeight: Math.max(...monitors.all.map(monitor => monitor.y + monitor.height)) - topEdge
    readonly property real mapScale: Math.min(width / deskWidth, 190 / deskHeight)
    readonly property real margin: (width - deskWidth * mapScale) / 2
    readonly property int gap: 3

    height: deskHeight * mapScale
    opacity: enabled ? 1 : 0.45

    Repeater {
        model: monitors.all

        MonitorTile {
            required property var modelData

            monitor: modelData
            x: map.margin + (modelData.x - map.leftEdge) * map.mapScale + map.gap
            y: (modelData.y - map.topEdge) * map.mapScale + map.gap
            width: modelData.width * map.mapScale - 2 * map.gap
            height: modelData.height * map.mapScale - 2 * map.gap
        }
    }
}
