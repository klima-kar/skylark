import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    // The monitors as they stand on the desk, scaled to the panel.
    readonly property var all: app.monitors
    readonly property real x0: Math.min(...all.map(m => m.x))
    readonly property real y0: Math.min(...all.map(m => m.y))
    readonly property real spanW: Math.max(...all.map(m => m.x + m.w)) - x0
    readonly property real spanH: Math.max(...all.map(m => m.y + m.h)) - y0
    title: qsTr("Screen and privacy")
    sub: qsTr("What the assistant sees and touches. Sending, buying and deleting always need your consent.")

    Group {
        title: qsTr("What it sees")
        Setting {
            title: qsTr("Seeing the screen")
            note: qsTr("A picture of the monitor under the cursor goes with the command. The model gets it only when the assistant has to look.")
            Toggle { checked: p.v.screen_share; onPicked: on => app.set("screen_share", on) }
        }
        Setting {
            below: true
            title: qsTr("Monitors")
            note: !p.v.screen_share ? qsTr("Seeing the screen is off: no monitor is shown to the assistant.")
                : p.all.length > 1 ? qsTr("Click a monitor to switch it off. For the assistant it stops existing.") : ""
            visible: p.all.length > 0
            Item {
                id: desk
                readonly property real k: Math.min(parent.width / p.spanW, 190 / p.spanH)
                readonly property real margin: (parent.width - p.spanW * k) / 2
                width: parent.width; height: p.spanH * k
                enabled: p.v.screen_share; opacity: enabled ? 1 : 0.45
                Repeater {
                    model: p.all
                    Rectangle {
                        id: mon
                        required property var modelData
                        readonly property bool on: !p.v.desk_screens.length || p.v.desk_screens.indexOf(modelData.id) >= 0
                        x: desk.margin + (modelData.x - p.x0) * desk.k + 3; y: (modelData.y - p.y0) * desk.k + 3
                        width: modelData.w * desk.k - 6; height: modelData.h * desk.k - 6
                        radius: 10
                        color: on ? Qt.alpha(p.theme.main, 0.13) : "transparent"
                        border.color: on ? p.theme.main : p.theme.stroke; border.width: on ? 2 : 1
                        activeFocusOnTab: true
                        Accessible.role: Accessible.CheckBox
                        Accessible.name: modelData.label
                        Accessible.checked: on
                        Keys.onReturnPressed: app.useMonitor(modelData.id, !on)
                        Keys.onSpacePressed: app.useMonitor(modelData.id, !on)
                        Column {
                            anchors.centerIn: parent; width: parent.width - 16; spacing: 2
                            Text {
                                width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
                                text: mon.modelData.label; font.weight: Font.DemiBold; color: mon.on ? p.theme.ink : p.theme.soft
                            }
                            Text {
                                width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; font.pixelSize: 12
                                text: (mon.on ? qsTr("Seen") : qsTr("Not seen")) + " · " + mon.modelData.size; color: p.theme.soft
                            }
                        }
                        Focus { shown: mon.activeFocus }
                        HoverHandler { cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: app.useMonitor(mon.modelData.id, !mon.on) }
                    }
                }
            }
        }
        Setting {
            title: qsTr("Names of the buttons in windows")
            note: qsTr("With them “click Log in” hits without guessing. After switching this on, restart your browser.")
            Toggle { checked: p.v.accessibility; onPicked: on => app.set("accessibility", on) }
        }
    }

    Group {
        title: qsTr("Browser")
        Setting {
            title: qsTr("Open pages in")
            Choice { options: app.browsers; value: p.v.browser; onPicked: id => app.set("browser", id) }
        }
        Setting {
            title: qsTr("Search the web with")
            Choice { options: app.searchEngines; value: p.v.search_engine; onPicked: id => app.set("search_engine", id) }
        }
        Setting {
            title: qsTr("Search the bookmarks and history")
            note: qsTr("The assistant finds pages by name. The model gets only the few best matches.")
            Toggle { checked: p.v.browser_history; onPicked: on => app.set("browser_history", on) }
        }
    }

    Group {
        title: qsTr("Recordings")
        Setting {
            title: qsTr("Keep the last recordings")
            note: qsTr("Useful to see why something was misheard. They stay on this computer.")
            Slide { from: 0; to: 200; step: 10; value: p.v.keep_clips; show: v => v ? v + "" : qsTr("nothing"); onMoved: v => app.set("keep_clips", v) }
        }
        Setting {
            title: qsTr("Folder with the recordings")
            Btn { text: qsTr("Open"); onClicked: app.open("clips") }
        }
    }
}
