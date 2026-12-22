import QtQuick
import QtQuick.Layouts

// A list of words: click × to drop one, type and press Enter to add.
Flow {
    id: c
    property var theme: app.theme
    property var words: []
    property string hint: "Dodaj…"
    signal changed(var words)
    spacing: 7
    function add(text) {
        var now = Array.from(words), more = text.split(",").map(w => w.trim()).filter(w => w && now.indexOf(w) < 0)
        if (more.length) changed(now.concat(more))
    }
    Repeater {
        model: c.words
        Rectangle {
            id: chip
            required property var modelData
            required property int index
            width: t.implicitWidth + 40; height: 30; radius: 15
            color: c.theme.field; border.color: c.theme.line
            Text { id: t; x: 13; anchors.verticalCenter: parent.verticalCenter; text: chip.modelData; color: c.theme.ink }
            Text {
                anchors.right: parent.right; anchors.rightMargin: 11; anchors.verticalCenter: parent.verticalCenter
                text: "×"; font.pixelSize: 16; color: x.containsMouse ? c.theme.bad : c.theme.soft
            }
            MouseArea {
                id: x
                anchors.right: parent.right; width: 28; height: parent.height
                hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                Accessible.role: Accessible.Button
                Accessible.name: "Usuń: " + chip.modelData
                onClicked: { var w = Array.from(c.words); w.splice(chip.index, 1); c.changed(w) }
            }
        }
    }
    Field {
        id: f
        width: 170; height: 30; placeholderText: c.hint
        onDone: text => { c.add(text); f.text = "" }
    }
}
