import QtQuick
import QtQuick.Templates as T

T.TextField {
    id: f
    property var theme: app.theme
    property string value: ""
    property bool keep: false  // emptied, it takes its text back: only a button removes
    signal done(string text)
    implicitWidth: 240; implicitHeight: 36
    leftPadding: 12; rightPadding: 12
    verticalAlignment: Text.AlignVCenter
    text: value
    onValueChanged: if (!activeFocus) text = value
    color: theme.ink
    selectionColor: theme.accent
    selectedTextColor: theme.accentInk
    placeholderTextColor: theme.soft
    selectByMouse: true
    onEditingFinished: {
        if (keep && !text.trim()) text = value
        if (text !== value) done(text)
    }
    Text {
        x: 12; anchors.verticalCenter: parent.verticalCenter
        width: parent.width - 24; elide: Text.ElideRight
        text: f.placeholderText; color: f.theme.soft
        visible: !f.text && !f.preeditText
    }
    background: Rectangle {
        radius: 10
        color: f.theme.field
        border.color: f.activeFocus ? f.theme.accent : f.theme.stroke
        border.width: f.activeFocus ? 2 : 1
    }
}
