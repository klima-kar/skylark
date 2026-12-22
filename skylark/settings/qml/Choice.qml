import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Templates as Templates

Templates.ComboBox {
    id: choice

    property var options: []
    property string value: ""
    property string placeholder: qsTr("Default")

    signal picked(string id)

    function showValue() {
        currentIndex = (options || []).findIndex(option => option.id === value);
    }

    function pick(index) {
        if (options[index].id !== value)
            picked(options[index].id);
    }

    implicitWidth: 240
    implicitHeight: 36
    opacity: enabled ? 1 : 0.45
    model: options
    textRole: "label"
    valueRole: "id"
    Component.onCompleted: showValue()
    onValueChanged: showValue()
    onModelChanged: Qt.callLater(showValue)
    onActivated: index => pick(index)

    background: Rectangle {
        radius: 10
        color: theme.field
        border.color: choice.popup.visible ? theme.accent : theme.outline
        border.width: choice.popup.visible ? 2 : 1
    }

    contentItem: Text {
        readonly property string unlistedValue: choice.value || choice.placeholder

        leftPadding: 12
        rightPadding: 30
        text: choice.currentIndex >= 0 ? choice.displayText : unlistedValue
        color: theme.text
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
    }

    indicator: Text {
        anchors.verticalCenter: parent.verticalCenter
        x: choice.width - width - 12
        text: "⌄"
        color: theme.faintText
        font.pixelSize: 16

        transform: Translate {
            y: -3
        }
    }

    delegate: Templates.ItemDelegate {
        id: item

        required property int index
        required property var modelData
        readonly property bool chosen: choice.currentIndex === index

        width: ListView.view.width
        height: 36
        highlighted: choice.highlightedIndex === index

        background: Rectangle {
            radius: 8
            color: item.highlighted ? theme.hover : "transparent"
        }

        contentItem: Text {
            leftPadding: 10
            rightPadding: 28
            text: item.modelData.label
            color: item.chosen ? theme.accent : theme.text
            font.weight: item.chosen ? Font.DemiBold : Font.Normal
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }

        Text {
            anchors {
                right: parent.right
                rightMargin: 10
                verticalCenter: parent.verticalCenter
            }
            visible: item.chosen
            text: "✓"
            color: theme.accent
            font.weight: Font.DemiBold
        }
    }

    popup: Templates.Popup {
        y: choice.height + 5
        width: Math.max(choice.width, 240)
        height: Math.min(contentItem.implicitHeight + 10, 330)
        padding: 5

        background: Rectangle {
            radius: 12
            color: theme.panel
            border.color: theme.divider
        }

        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: choice.popup.visible ? choice.delegateModel : null
            currentIndex: choice.highlightedIndex
            boundsBehavior: Flickable.StopAtBounds

            ScrollBar.vertical: ScrollBar {
                policy: contentHeight > height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff

                contentItem: Rectangle {
                    implicitWidth: 5
                    radius: 3
                    color: theme.faintText
                    opacity: 0.5
                }
            }
        }
    }

    PointingHand {}

    FocusRing {
        shown: choice.visualFocus && !choice.popup.visible
    }
}
