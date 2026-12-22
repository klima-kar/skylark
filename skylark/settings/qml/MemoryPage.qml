import QtQuick
import QtQuick.Layouts

Page {
    id: page

    readonly property int nameWidth: 190
    readonly property int buttonWidth: 96
    readonly property int placeCountSoThatFieldsKeepFocus: knowledge.places.length
    readonly property int factCountSoThatFieldsKeepFocus: knowledge.facts.length

    title: qsTr("Pages and memory")
    subtitle: qsTr("What the assistant has learned from you. You can do the same aloud: “remember that…”, “save this as my morning routine”.")

    Group {
        title: qsTr("Your pages")

        Repeater {
            model: page.placeCountSoThatFieldsKeepFocus

            FieldsSetting {
                id: placeRow

                required property int index
                readonly property var place: knowledge.places[index] || { name: "", url: "" }

                Field {
                    Layout.preferredWidth: page.nameWidth
                    neverEmpty: true
                    value: placeRow.place.name
                    onPicked: name => knowledge.changePlace(placeRow.place.name, name, placeRow.place.url)
                }

                Field {
                    Layout.fillWidth: true
                    neverEmpty: true
                    value: placeRow.place.url
                    onPicked: url => knowledge.changePlace(placeRow.place.name, placeRow.place.name, url)
                }

                ActionButton {
                    Layout.preferredWidth: page.buttonWidth
                    quiet: true
                    danger: true
                    text: qsTr("Remove")
                    onClicked: knowledge.removePlace(placeRow.place.name)
                }
            }
        }

        FieldsSetting {
            id: newPlace

            readonly property bool complete: !!placeName.text.trim() && !!placeAddress.text.trim()

            function save() {
                if (!complete)
                    return;
                knowledge.addPlace(placeName.text, placeAddress.text);
                placeName.clear();
                placeAddress.clear();
                placeName.forceActiveFocus();
            }

            note: knowledge.places.length
                ? ""
                : qsTr("The name you say, and the address. It comes before your bookmarks.")

            Field {
                id: placeName

                Layout.preferredWidth: page.nameWidth
                placeholderText: qsTr("What you call it")
                onAccepted: placeAddress.forceActiveFocus()
            }

            Field {
                id: placeAddress

                Layout.fillWidth: true
                placeholderText: qsTr("Address")
                onAccepted: newPlace.save()
            }

            ActionButton {
                Layout.preferredWidth: page.buttonWidth
                enabled: newPlace.complete
                text: qsTr("Add")
                onClicked: newPlace.save()
            }
        }
    }

    Group {
        title: qsTr("To remember")

        Repeater {
            model: page.factCountSoThatFieldsKeepFocus

            FieldsSetting {
                id: factRow

                required property int index

                Field {
                    Layout.fillWidth: true
                    neverEmpty: true
                    value: knowledge.facts[factRow.index] || ""
                    onPicked: text => knowledge.changeFact(factRow.index, text)
                }

                ActionButton {
                    Layout.preferredWidth: page.buttonWidth
                    quiet: true
                    danger: true
                    text: qsTr("Forget")
                    onClicked: knowledge.forgetFact(factRow.index)
                }
            }
        }

        FieldsSetting {
            id: newFact

            readonly property bool complete: !!factText.text.trim()

            function save() {
                if (!complete)
                    return;
                knowledge.addFact(factText.text);
                factText.clear();
            }

            note: knowledge.facts.length ? "" : qsTr("Nothing yet. One plain sentence at a time.")

            Field {
                id: factText

                Layout.fillWidth: true
                placeholderText: qsTr("e.g. The server is called Atlas.")
                onAccepted: newFact.save()
            }

            ActionButton {
                Layout.preferredWidth: page.buttonWidth
                enabled: newFact.complete
                text: qsTr("Add")
                onClicked: newFact.save()
            }
        }
    }

    Group {
        title: qsTr("Routines")

        Setting {
            visible: !knowledge.routines.length
            note: qsTr("None yet. Arrange the windows the way you like and say: “save the window layout as work”.")
        }

        Repeater {
            model: knowledge.routines

            Setting {
                id: routine

                required property var modelData

                title: modelData.name
                note: modelData.steps

                Row {
                    spacing: 4

                    ActionButton {
                        enabled: !!service.status.alive
                        text: qsTr("Run")
                        onClicked: knowledge.runRoutine(routine.modelData.name)
                    }

                    ActionButton {
                        enabled: !!service.status.alive
                        quiet: true
                        danger: true
                        text: qsTr("Remove")
                        onClicked: knowledge.removeRoutine(routine.modelData.name)
                    }
                }
            }
        }
    }
}
