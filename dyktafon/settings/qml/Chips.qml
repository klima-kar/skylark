import QtQuick
import QtQuick.Layouts
import QtQuick.Templates as T

// A list of words: click × (or Backspace in the empty field) to drop one, type and press Enter to add.
Flow {
    id: c
    property var theme: app.theme
    property var words: []
    property string hint: qsTr("Add…")
    signal changed(var words)
    spacing: 7
    function add(text) {
        var now = Array.from(words), more = text.split(",").map(w => w.trim()).filter(w => w && now.indexOf(w) < 0)
        if (more.length) changed(now.concat(more))
    }
    function drop(i) { var w = Array.from(words); w.splice(i, 1); changed(w) }
    Repeater {
        model: c.words
        Rectangle {
            id: chip
            required property var modelData
            required property int index
            width: t.implicitWidth + 40; height: 30; radius: 15
            color: c.theme.field; border.color: c.theme.stroke
            Text { id: t; x: 13; anchors.verticalCenter: parent.verticalCenter; text: chip.modelData; color: c.theme.ink }
            T.AbstractButton {
                id: x
                anchors.right: parent.right; width: 28; height: parent.height
                Accessible.name: qsTr("Remove: %1").arg(chip.modelData)
                onClicked: c.drop(chip.index)
                contentItem: Text {
                    text: "×"; font.pixelSize: 16; rightPadding: 4; color: x.hovered || x.visualFocus ? c.theme.bad : c.theme.soft
                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
            }
            Focus { shown: x.visualFocus; radius: 18 }
        }
    }
    Field {
        id: f
        width: 170; height: 30; placeholderText: c.hint
        onDone: text => { c.add(text); f.text = "" }
        Keys.onPressed: e => { if (e.key === Qt.Key_Backspace && !text && c.words.length) { c.drop(c.words.length - 1); e.accepted = true } }
    }
}
