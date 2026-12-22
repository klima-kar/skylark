import QtQuick
import QtQuick.Templates as Templates

Rectangle {
    id: segments

    property var options: []
    property string value: ""

    signal picked(string id)

    implicitWidth: row.implicitWidth + 6
    implicitHeight: 36
    radius: 10
    color: theme.field
    border.color: theme.outline

    Row {
        id: row

        x: 3
        y: 3
        height: parent.height - 6

        Repeater {
            model: segments.options

            Templates.Button {
                id: segment

                required property var modelData
                readonly property bool chosen: modelData.id === segments.value

                function fill() {
                    if (chosen)
                        return theme.primary;
                    return hovered ? theme.hover : "transparent";
                }

                width: label.implicitWidth + 24
                height: row.height
                onClicked: {
                    if (!chosen)
                        segments.picked(modelData.id);
                }

                background: Rectangle {
                    radius: 8
                    color: segment.fill()
                }

                contentItem: CenteredText {
                    id: label

                    text: segment.modelData.label
                    color: segment.chosen ? theme.textOnPrimary : theme.text
                    font.weight: segment.chosen ? Font.DemiBold : Font.Normal
                }

                PointingHand {}

                FocusRing {
                    shown: segment.visualFocus
                }
            }
        }
    }
}
