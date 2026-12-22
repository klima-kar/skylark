import QtQuick
import QtQuick.Templates as Templates

Flow {
    id: list

    property var words: []

    signal picked(var words)

    function addWords(text) {
        const known = Array.from(words);
        const added = text.split(",").map(word => word.trim()).filter(word => word && !known.includes(word));
        if (added.length)
            picked(known.concat(added));
    }

    function remove(index) {
        picked(Array.from(words).filter((_, other) => other !== index));
    }

    spacing: 7

    Repeater {
        model: list.words

        Rectangle {
            id: chip

            required property var modelData
            required property int index

            width: word.implicitWidth + 40
            height: 30
            radius: 15
            color: theme.field
            border.color: theme.outline

            Text {
                id: word

                anchors.verticalCenter: parent.verticalCenter
                x: 13
                text: chip.modelData
                color: theme.text
            }

            Templates.AbstractButton {
                id: removeButton

                anchors.right: parent.right
                width: 28
                height: parent.height
                Accessible.name: qsTr("Remove: %1").arg(chip.modelData)
                onClicked: list.remove(chip.index)

                contentItem: CenteredText {
                    rightPadding: 4
                    text: "×"
                    color: removeButton.hovered || removeButton.visualFocus ? theme.bad : theme.faintText
                    font.pixelSize: 16
                }

                PointingHand {}
            }

            FocusRing {
                shown: removeButton.visualFocus
                radius: 18
            }
        }
    }

    Field {
        id: newWord

        width: 170
        height: 30
        placeholderText: qsTr("Add…")
        onPicked: text => {
            list.addWords(text);
            clear();
        }
        Keys.onPressed: event => {
            if (event.key !== Qt.Key_Backspace || text || !list.words.length)
                return;
            list.remove(list.words.length - 1);
            event.accepted = true;
        }
    }
}
