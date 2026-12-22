import QtQuick

Rectangle {
    id: toast

    property real availableWidth: 0
    property bool isProblem: false

    function show(text, problem) {
        message.text = text;
        isProblem = problem;
        appearance.restart();
    }

    width: Math.min(message.implicitWidth + 40, availableWidth - 60)
    height: message.height + 22
    radius: 12
    opacity: 0
    visible: opacity > 0
    color: isProblem ? theme.bad : theme.primary

    Text {
        id: message

        x: 20
        y: 11
        width: Math.min(implicitWidth, toast.availableWidth - 100)
        textFormat: Text.PlainText
        color: toast.isProblem ? theme.textOnBad : theme.textOnPrimary
        wrapMode: Text.WordWrap
    }

    SequentialAnimation {
        id: appearance

        NumberAnimation {
            target: toast
            property: "opacity"
            to: 1
            duration: 120
        }

        PauseAnimation {
            duration: toast.isProblem ? 6000 : 2400
        }

        NumberAnimation {
            target: toast
            property: "opacity"
            to: 0
            duration: 300
        }
    }
}
