import QtQuick

LogoMark {
    id: bird

    property var status: ({})
    property bool working: false
    property real beat: 0
    readonly property bool asleep: !status.alive || !!status.paused
    readonly property real loudness: Math.min(1, (status.level || 0) * 3)

    function stateColor() {
        if (asleep)
            return theme.faintText;
        if (status.recording)
            return { new: theme.newCommand, continue: theme.followUp }[status.kind] || theme.accent;
        return working ? theme.working : theme.text;
    }

    function wingPosition() {
        if (status.recording)
            return (0.2 + 0.8 * loudness) * Math.sin(beat * 2 * Math.PI);
        return asleep ? -0.8 : 0;
    }

    color: stateColor()
    wingLift: wingPosition()

    Behavior on color {
        ColorAnimation {
            duration: 200
        }
    }

    NumberAnimation on beat {
        running: !!bird.status.recording
        from: 0
        to: 1
        duration: 620
        loops: Animation.Infinite
    }
}
