import QtQuick
import QtQuick.Templates as T

// A drop-down list of {id, label}.
T.ComboBox {
    id: c
    property var theme: app.theme
    property var options: []
    property string value: ""
    signal picked(string id)
    implicitWidth: 240; implicitHeight: 36
    model: options
    textRole: "label"; valueRole: "id"
    function at() { for (var i = 0; i < options.length; i++) if (options[i].id === value) return i; return -1 }
    currentIndex: at()
    onValueChanged: currentIndex = at()
    onOptionsChanged: currentIndex = at()
    onActivated: i => { if (options[i].id !== value) picked(options[i].id) }
    background: Rectangle {
        radius: 10; color: c.theme.field
        border.color: c.popup.visible ? c.theme.accent : c.theme.line
        border.width: c.popup.visible ? 2 : 1
    }
    contentItem: Text {
        leftPadding: 12; rightPadding: 30
        text: c.displayText; color: c.theme.ink; elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }
    indicator: Text {
        x: c.width - width - 12; anchors.verticalCenter: parent.verticalCenter
        text: "⌄"; color: c.theme.soft; font.pixelSize: 16
        transform: Translate { y: -3 }
    }
    delegate: T.ItemDelegate {
        id: row
        required property int index
        required property var modelData
        width: ListView.view.width; height: 36
        highlighted: c.highlightedIndex === index
        background: Rectangle { radius: 8; color: row.highlighted ? c.theme.hover : "transparent" }
        contentItem: Text {
            leftPadding: 10; rightPadding: 10
            text: row.modelData.label; elide: Text.ElideRight
            color: c.currentIndex === row.index ? c.theme.accent : c.theme.ink
            font.weight: c.currentIndex === row.index ? Font.DemiBold : Font.Normal
            verticalAlignment: Text.AlignVCenter
        }
    }
    popup: T.Popup {
        y: c.height + 5; width: Math.max(c.width, 240); padding: 5
        height: Math.min(contentItem.implicitHeight + 10, 330)
        contentItem: ListView {
            clip: true; implicitHeight: contentHeight
            model: c.popup.visible ? c.delegateModel : null
            currentIndex: c.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds
        }
        background: Rectangle { radius: 12; color: c.theme.panel; border.color: c.theme.line }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Focus { shown: c.visualFocus && !c.popup.visible }
}
