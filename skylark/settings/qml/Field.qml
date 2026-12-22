import QtQuick
import QtQuick.Templates as Templates

Templates.TextField {
    id: field

    property string value: ""
    property bool neverEmpty: false

    signal picked(string text)

    implicitWidth: 240
    implicitHeight: 36
    leftPadding: 12
    rightPadding: 12
    verticalAlignment: Text.AlignVCenter
    text: value
    color: theme.text
    selectionColor: theme.accent
    selectedTextColor: theme.textOnAccent
    placeholderTextColor: theme.faintText
    selectByMouse: true
    onValueChanged: {
        if (!activeFocus)
            text = value;
    }
    onEditingFinished: {
        if (neverEmpty && !text.trim())
            text = value;
        if (text !== value)
            picked(text);
    }

    background: Rectangle {
        radius: 10
        color: theme.field
        border.color: field.activeFocus ? theme.accent : theme.outline
        border.width: field.activeFocus ? 2 : 1
    }

    Text {
        anchors.verticalCenter: parent.verticalCenter
        x: 12
        width: parent.width - 24
        visible: !field.text && !field.preeditText
        text: field.placeholderText
        color: theme.faintText
        elide: Text.ElideRight
    }
}
