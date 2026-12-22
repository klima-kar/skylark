import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property int broken: app.checks.filter(c => c.state === "fail").length
    readonly property int weak: app.checks.filter(c => c.state === "warn").length
    title: "Diagnostyka"
    sub: app.checking || !app.checks.length ? "Sprawdzam…" : broken ? "Do naprawy: " + broken + "." : weak ? "Działa. Do poprawienia: " + weak + "." : "Wszystko działa."
    Component.onCompleted: app.check()

    Group {
        Repeater {
            // What needs a hand comes first.
            model: ["fail", "warn", "ok"].reduce((all, s) => all.concat(app.checks.filter(c => c.state === s)), [])
            Setting {
                id: row
                required property var modelData
                title: modelData.title
                note: modelData.detail
                Row {
                    spacing: 10
                    Btn { visible: !!row.modelData.fix; quiet: true; text: "Kopiuj naprawę"; onClicked: app.copy(row.modelData.fix) }
                    Text {
                        height: 36; verticalAlignment: Text.AlignVCenter; font.weight: Font.DemiBold
                        text: ({ ok: "Działa", warn: "Ograniczone", fail: "Nie działa" })[row.modelData.state]
                        color: ({ ok: p.theme.good, warn: p.theme.warn, fail: p.theme.bad })[row.modelData.state]
                    }
                }
            }
        }
        Setting { visible: !app.checks.length; title: "Sprawdzam…" }
    }

    Row {
        spacing: 8
        Btn { text: "Sprawdź jeszcze raz"; primary: true; enabled: !app.checking; onClicked: app.check() }
        Btn { text: "Uruchom usługę ponownie"; onClicked: app.restart() }
        Btn { text: "Log"; onClicked: app.open("log") }
        Btn { text: "Plik ustawień"; onClicked: app.open("config") }
    }
    Text {
        Layout.fillWidth: true; wrapMode: Text.WordWrap; color: p.theme.soft; font.pixelSize: 13
        text: "Naprawę możesz wkleić do terminala albo dać swojemu agentowi. To samo w terminalu: dyktafon doctor"
    }
}
