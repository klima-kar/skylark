import QtQuick
import QtQuick.Templates as Templates

Row {
    id: valueSlider

    property real from: 0
    property real to: 1
    property real step: 0.1
    property real value: 0
    property var format: value => value.toFixed(1)

    signal picked(real value)

    function pickWhenLetGo() {
        const moved = Math.abs(slider.value - value) > step / 4;
        if (!slider.pressed && moved)
            picked(slider.value);
    }

    function pickWhenMovedByKeysOrWheel() {
        if (!slider.pressed)
            picked(slider.value);
    }

    spacing: 14

    Templates.Slider {
        id: slider

        width: 190
        height: 30
        from: valueSlider.from
        to: valueSlider.to
        stepSize: valueSlider.step
        snapMode: Templates.Slider.SnapAlways
        value: valueSlider.value
        onPressedChanged: valueSlider.pickWhenLetGo()
        onMoved: valueSlider.pickWhenMovedByKeysOrWheel()

        background: Rectangle {
            y: (parent.height - height) / 2
            width: parent.width
            height: 6
            radius: 3
            color: Qt.alpha(theme.outline, 0.55)

            Rectangle {
                width: slider.visualPosition * parent.width
                height: parent.height
                radius: 3
                color: theme.accent
            }
        }

        handle: Rectangle {
            x: slider.visualPosition * (slider.width - width)
            y: (slider.height - height) / 2
            width: 20
            height: 20
            radius: 10
            color: theme.panel
            border.color: theme.accent
            border.width: slider.pressed ? 7 : 5

            Behavior on border.width {
                NumberAnimation {
                    duration: 90
                }
            }
        }

        Connections {
            target: valueSlider

            function onValueChanged() {
                if (!slider.pressed)
                    slider.value = valueSlider.value;
            }
        }

        PointingHand {}

        FocusRing {
            shown: slider.visualFocus
        }
    }

    Text {
        width: 66
        height: 30
        text: valueSlider.format(slider.value)
        color: theme.text
        font.weight: Font.Medium
        font.features: ({
                tnum: 1
            })
        horizontalAlignment: Text.AlignRight
        verticalAlignment: Text.AlignVCenter
    }
}
