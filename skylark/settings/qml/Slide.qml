import QtQuick
import QtQuick.Templates as T

Row {
    id: s
    property var theme: app.theme
    property real from: 0
    property real to: 1
    property real step: 0.1
    property real value: 0
    property var show: v => v.toFixed(1)
    signal moved(real v)
    spacing: 14
    T.Slider {
        id: t
        width: 190; height: 30
        from: s.from; to: s.to; stepSize: s.step; snapMode: T.Slider.SnapAlways
        value: s.value
        Connections { target: s; function onValueChanged() { if (!t.pressed) t.value = s.value } }
        // Written once, when let go; keys and the wheel write at once.
        onPressedChanged: if (!pressed && Math.abs(value - s.value) > s.step / 4) s.moved(value)
        onMoved: if (!pressed) s.moved(value)
        background: Rectangle {
            y: (parent.height - height) / 2; width: parent.width; height: 6; radius: 3; color: Qt.alpha(s.theme.stroke, 0.55)
            Rectangle { width: t.visualPosition * parent.width; height: 6; radius: 3; color: s.theme.accent }
        }
        handle: Rectangle {
            x: t.visualPosition * (t.width - width); y: (t.height - height) / 2
            width: 20; height: 20; radius: 10; color: s.theme.panel
            border.color: s.theme.accent; border.width: t.pressed ? 7 : 5
            Behavior on border.width { NumberAnimation { duration: 90 } }
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
        Focus { shown: t.visualFocus }
    }
    Text {
        width: 66; height: 30; verticalAlignment: Text.AlignVCenter; horizontalAlignment: Text.AlignRight
        text: s.show(t.value); color: s.theme.ink; font.weight: Font.Medium
        font.features: { "tnum": 1 }
    }
}
