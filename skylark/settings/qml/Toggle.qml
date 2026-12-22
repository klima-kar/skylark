import QtQuick
import QtQuick.Templates as Templates

Templates.Switch {
    id: toggle

    signal picked(bool on)

    implicitWidth: 44
    implicitHeight: 26
    onToggled: picked(checked)

    indicator: Rectangle {
        anchors.fill: parent
        radius: height / 2
        color: toggle.checked ? theme.accent : "transparent"
        border.color: toggle.checked ? theme.accent : theme.faintText
        border.width: toggle.checked ? 0 : 1.5

        Behavior on color {
            ColorAnimation {
                duration: 140
            }
        }

        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            x: toggle.checked ? parent.width - width - 3 : 6
            width: toggle.checked ? 20 : 14
            height: width
            radius: width / 2
            color: toggle.checked ? "white" : theme.faintText

            Behavior on x {
                NumberAnimation {
                    duration: 140
                    easing.type: Easing.OutCubic
                }
            }

            Behavior on width {
                NumberAnimation {
                    duration: 140
                }
            }
        }
    }

    PointingHand {}

    FocusRing {
        shown: toggle.visualFocus
        radius: 16
    }
}
