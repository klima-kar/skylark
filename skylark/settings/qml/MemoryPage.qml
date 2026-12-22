import QtQuick
import QtQuick.Layouts

// The rows are counted, not rebuilt: a changed name must not take the keyboard away from the field after it.
Page {
    id: p
    readonly property int nameWidth: 190
    readonly property int buttonWidth: 96
    title: qsTr("Pages and memory")
    sub: qsTr("What the assistant has learned from you. You can do the same aloud: “remember that…”, “save this as my morning routine”.")

    Group {
        title: qsTr("Your pages")
        Repeater {
            model: app.places.length
            Setting {
                id: place
                required property int index
                readonly property var item: app.places[index] || { name: "", url: "" }
                below: true
                RowLayout {
                    width: parent.width; spacing: 8
                    Field { keep: true; Layout.preferredWidth: p.nameWidth; value: place.item.name; onDone: t => app.putPlace(place.item.name, t, place.item.url) }
                    Field { keep: true; Layout.fillWidth: true; value: place.item.url; onDone: t => app.putPlace(place.item.name, place.item.name, t) }
                    Btn { quiet: true; danger: true; Layout.preferredWidth: p.buttonWidth; text: qsTr("Remove"); onClicked: app.putPlace(place.item.name, "", "") }
                }
            }
        }
        Setting {
            below: true
            note: app.places.length ? "" : qsTr("The name you say, and the address. It comes before your bookmarks.")
            RowLayout {
                id: add
                width: parent.width; spacing: 8
                readonly property bool full: !!n.text.trim() && !!u.text.trim()
                function save() { if (full) { app.putPlace("", n.text, u.text); n.clear(); u.clear(); n.forceActiveFocus() } }
                Field { id: n; Layout.preferredWidth: p.nameWidth; placeholderText: qsTr("What you call it"); onAccepted: u.forceActiveFocus() }
                Field { id: u; Layout.fillWidth: true; placeholderText: qsTr("Address"); onAccepted: add.save() }
                Btn { Layout.preferredWidth: p.buttonWidth; text: qsTr("Add"); enabled: add.full; onClicked: add.save() }
            }
        }
    }

    Group {
        title: qsTr("To remember")
        Repeater {
            model: app.memory.length
            Setting {
                id: fact
                required property int index
                below: true
                RowLayout {
                    width: parent.width; spacing: 8
                    Field { keep: true; Layout.fillWidth: true; value: app.memory[fact.index] || ""; onDone: t => app.putMemory(fact.index, t) }
                    Btn { quiet: true; danger: true; Layout.preferredWidth: p.buttonWidth; text: qsTr("Forget"); onClicked: app.putMemory(fact.index, "") }
                }
            }
        }
        Setting {
            below: true
            note: app.memory.length ? "" : qsTr("Nothing yet. One plain sentence at a time.")
            RowLayout {
                width: parent.width; spacing: 8
                function save() { if (m.text.trim()) { app.putMemory(-1, m.text); m.clear() } }
                Field { id: m; Layout.fillWidth: true; placeholderText: qsTr("e.g. The server is called Atlas."); onAccepted: parent.save() }
                Btn { Layout.preferredWidth: p.buttonWidth; text: qsTr("Add"); enabled: !!m.text.trim(); onClicked: parent.save() }
            }
        }
    }

    Group {
        title: qsTr("Routines")
        Setting {
            visible: !app.routines.length
            note: qsTr("None yet. Arrange the windows the way you like and say: “save the window layout as work”.")
        }
        Repeater {
            model: app.routines
            Setting {
                required property var modelData
                title: modelData.name
                note: modelData.steps
                Row {
                    spacing: 4
                    Btn { text: qsTr("Run"); enabled: !!app.status.alive; onClicked: app.runRoutine(modelData.name) }
                    Btn { quiet: true; danger: true; text: qsTr("Remove"); enabled: !!app.status.alive; onClicked: app.dropRoutine(modelData.name) }
                }
            }
        }
    }
}
