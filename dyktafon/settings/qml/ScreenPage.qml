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
    readonly property real k: Math.min(560 / spanW, 190 / spanH)
    title: "Ekran i prywatność"
    sub: "Co asystent widzi i czego dotyka. Wysłanie, zakup i usunięcie zawsze wymagają Twojej zgody."

    Group {
        title: "Co widzi"
        Setting {
            title: "Podgląd ekranu"
            note: "Zrzut monitora pod kursorem idzie razem z poleceniem. Do modelu trafia dopiero wtedy, gdy asystent musi go obejrzeć."
            Toggle { checked: p.v.screen_share; onPicked: on => app.set("screen_share", on) }
        }
        Setting {
            below: true
            title: "Monitory"
            note: "Kliknij, żeby wyłączyć monitor. Dla asystenta przestaje istnieć."
            Item {
                width: p.spanW * p.k; height: p.spanH * p.k
                Repeater {
                    model: p.all
                    Rectangle {
                        id: mon
                        required property var modelData
                        readonly property bool on: !p.v.desk_screens.length || p.v.desk_screens.indexOf(modelData.id) >= 0
                        x: (modelData.x - p.x0) * p.k + 3; y: (modelData.y - p.y0) * p.k + 3
                        width: modelData.w * p.k - 6; height: modelData.h * p.k - 6
                        radius: 10
                        color: on ? p.theme.main : "transparent"
                        border.color: on ? p.theme.main : p.theme.soft; border.width: 1.5
                        activeFocusOnTab: true
                        Accessible.role: Accessible.CheckBox
                        Accessible.name: modelData.label
                        Accessible.checked: on
                        Keys.onSpacePressed: app.useMonitor(modelData.id, !on)
                        Column {
                            anchors.centerIn: parent; width: parent.width - 16; spacing: 2
                            Text {
                                width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight
                                text: mon.modelData.label; font.weight: Font.DemiBold; color: mon.on ? p.theme.mainInk : p.theme.soft
                            }
                            Text {
                                width: parent.width; horizontalAlignment: Text.AlignHCenter; elide: Text.ElideRight; font.pixelSize: 12
                                text: mon.modelData.id + ", " + mon.modelData.size; color: mon.on ? p.theme.mainInk : p.theme.soft; opacity: 0.85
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
            title: "Nazwy przycisków w oknach"
            note: "Dzięki nim „kliknij Zaloguj” trafia bez zgadywania. Po włączeniu uruchom ponownie przeglądarkę."
            Toggle { checked: p.v.accessibility; onPicked: on => app.set("accessibility", on) }
        }
    }

    Group {
        title: "Przeglądarka"
        Setting {
            title: "Otwieraj strony w"
            Choice { options: app.browsers; value: p.v.browser; onPicked: id => app.set("browser", id) }
        }
        Setting {
            title: "Szukaj w zakładkach i historii"
            note: "Asystent znajduje strony po nazwie. Model dostaje tylko kilka najlepszych trafień."
            Toggle { checked: p.v.browser_history; onPicked: on => app.set("browser_history", on) }
        }
    }

    Group {
        title: "Nagrania"
        Setting {
            title: "Zachowuj ostatnie nagrania"
            note: "Przydają się do sprawdzania, czemu coś źle usłyszał. Zostają na tym komputerze."
            Slide { from: 0; to: 200; step: 10; value: p.v.keep_clips; show: v => v ? v + "" : "żadnych"; onMoved: v => app.set("keep_clips", v) }
        }
        Setting {
            title: "Folder nagrań"
            Btn { text: "Otwórz"; onClicked: app.open("clips") }
        }
    }
}
