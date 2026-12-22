import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property int broken: app.checks.filter(c => c.state === "fail").length
    readonly property int weak: app.checks.filter(c => c.state === "warn").length
    title: qsTr("Diagnostics")
    sub: app.checking ? qsTr("Checking…") : !app.checks.length ? qsTr("No results.") : broken ? qsTr("To repair: %1.").arg(broken)
        : weak ? qsTr("It works. Could be better: %1.").arg(weak) : qsTr("Everything works.")
    Component.onCompleted: app.check()

    Group {
        opacity: app.checking && app.checks.length ? 0.55 : 1
        Repeater {
            // What needs a hand comes first.
            model: ["fail", "warn", "ok"].reduce((all, s) => all.concat(app.checks.filter(c => c.state === s)), [])
            Setting {
                id: row
                required property var modelData
                title: modelData.title
                note: modelData.detail
                code: modelData.fix
                Text {
                    font.weight: Font.DemiBold
                    text: ({ ok: qsTr("Works"), warn: qsTr("Limited"), fail: qsTr("Does not work") })[row.modelData.state]
                    color: ({ ok: p.theme.good, warn: p.theme.warn, fail: p.theme.bad })[row.modelData.state]
                }
            }
        }
        Setting { visible: !app.checks.length; title: app.checking ? qsTr("Checking…") : qsTr("No results.") }
    }

    Flow {
        Layout.fillWidth: true
        spacing: 8
        Btn { text: app.checking ? qsTr("Checking…") : qsTr("Check again"); primary: true; enabled: !app.checking; onClicked: app.check() }
        Btn { text: app.busy.service || qsTr("Restart the service"); enabled: !app.busy.service; onClicked: app.restart() }
        Btn { text: qsTr("Log"); onClicked: app.open("log") }
        Btn { text: qsTr("Settings file"); onClicked: app.open("config") }
        Btn { text: qsTr("Manual"); onClicked: app.open("readme") }
    }
    Text {
        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: p.theme.soft; font.pixelSize: 13
        text: qsTr("Paste a repair into a terminal, or give it to your agent. The same list in a terminal: %1").arg("dyktafon doctor")
    }
}
