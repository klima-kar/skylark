import QtQuick
import QtQuick.Layouts

Page {
    id: p
    title: "Strony i pamięć"
    sub: "Czego asystent się od Ciebie nauczył. To samo zrobisz głosem: „zapamiętaj, że…”, „zapamiętaj to jako poranny zestaw”."

    Group {
        title: "Twoje strony"
        Repeater {
            model: app.places
            Setting {
                id: place
                required property var modelData
                below: true
                RowLayout {
                    width: parent.width; spacing: 8
                    Field { Layout.preferredWidth: 190; value: place.modelData.name; onDone: t => app.putPlace(place.modelData.name, t, place.modelData.url) }
                    Field { Layout.fillWidth: true; value: place.modelData.url; onDone: t => app.putPlace(place.modelData.name, place.modelData.name, t) }
                    Btn { quiet: true; text: "Usuń"; onClicked: app.putPlace(place.modelData.name, "", "") }
                }
            }
        }
        Setting {
            below: true
            note: app.places.length ? "" : "Nazwa, którą mówisz, i adres. Ma pierwszeństwo przed zakładkami."
            RowLayout {
                width: parent.width; spacing: 8
                function save() { if (n.text && u.text) { app.putPlace("", n.text, u.text); n.clear(); u.clear() } }
                Field { id: n; Layout.preferredWidth: 190; placeholderText: "Jak ją nazywasz" }
                Field { id: u; Layout.fillWidth: true; placeholderText: "Adres"; onAccepted: parent.save() }
                Btn { text: "Dodaj"; enabled: n.text && u.text; onClicked: parent.save() }
            }
        }
    }

    Group {
        title: "Co ma pamiętać"
        Repeater {
            model: app.memory
            Setting {
                id: fact
                required property var modelData
                required property int index
                below: true
                RowLayout {
                    width: parent.width; spacing: 8
                    Field { Layout.fillWidth: true; value: fact.modelData; onDone: t => app.putMemory(fact.index, t) }
                    Btn { quiet: true; text: "Zapomnij"; onClicked: app.putMemory(fact.index, "") }
                }
            }
        }
        Setting {
            below: true
            RowLayout {
                width: parent.width; spacing: 8
                function save() { if (m.text) { app.putMemory(-1, m.text); m.clear() } }
                Field { id: m; Layout.fillWidth: true; placeholderText: "np. Serwer nazywa się Atlas."; onAccepted: parent.save() }
                Btn { text: "Dodaj"; enabled: m.text; onClicked: parent.save() }
            }
        }
    }

    Group {
        title: "Zestawy"
        Setting {
            visible: !app.routines.length
            note: "Jeszcze żadnego. Ustaw okna tak, jak lubisz, i powiedz: „zapamiętaj układ okien jako praca”."
        }
        Repeater {
            model: app.routines
            Setting {
                required property var modelData
                title: modelData.name
                note: "Kroki: " + modelData.steps
                Row {
                    spacing: 4
                    Btn { text: "Uruchom"; onClicked: app.runRoutine(modelData.name) }
                    Btn { quiet: true; text: "Usuń"; onClicked: app.dropRoutine(modelData.name) }
                }
            }
        }
    }
}
