import QtQuick
import QtQuick.Templates as Templates

Templates.Button {
    id: button

    property bool primary: false
    property bool quiet: false
    property bool danger: false

    function fill() {
        if (primary)
            return theme.primary;
        if (down)
            return theme.divider;
        if (hovered)
            return theme.hover;
        return quiet ? "transparent" : theme.panel;
    }

    function fillOpacity() {
        if (!primary)
            return 1;
        if (down)
            return 0.76;
        return hovered ? 0.88 : 1;
    }

    function textColor() {
        if (primary)
            return theme.textOnPrimary;
        return danger ? theme.bad : theme.text;
    }

    implicitWidth: label.implicitWidth + (quiet ? 20 : 30)
    implicitHeight: 36
    opacity: enabled ? 1 : 0.45

    background: Rectangle {
        radius: 10
        color: button.fill()
        opacity: button.fillOpacity()
        border.width: button.primary || button.quiet ? 0 : 1
        border.color: theme.outline
    }

    contentItem: CenteredText {
        id: label

        text: button.text
        color: button.textColor()
        font.weight: button.primary ? Font.DemiBold : Font.Medium
    }

    PointingHand {}

    FocusRing {
        shown: button.visualFocus
    }
}
