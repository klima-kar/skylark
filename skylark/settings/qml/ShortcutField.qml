import QtQuick

Row {
    id: shortcutField

    property string value: ""

    signal picked(string keys)

    function shownText() {
        if (box.recording)
            return qsTr("Press the shortcut…");
        return value ? value.split("+").join("  +  ") : qsTr("None. Click to set");
    }

    spacing: 8

    ActionButton {
        text: qsTr("Remove")
        quiet: true
        visible: !!shortcutField.value
        onClicked: shortcutField.picked("")
    }

    Rectangle {
        id: box

        property bool recording: false
        readonly property bool showsShortcut: !!shortcutField.value && !recording
        readonly property int daemonStopsListeningMs: 10000

        function finish(keys) {
            recording = false;
            shortcutField.picked(keys);
        }

        function startOnPress(event) {
            if (![Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space].includes(event.key))
                return;
            recording = true;
            event.accepted = true;
        }

        function recordPress(event) {
            const leavesField = [Qt.Key_Tab, Qt.Key_Backtab].includes(event.key) && !(event.modifiers & ~Qt.ShiftModifier);
            if (leavesField)
                return;
            event.accepted = true;
            if (event.key === Qt.Key_Escape) {
                recording = false;
                return;
            }
            if (event.key === Qt.Key_Backspace && !event.modifiers) {
                finish("");
                return;
            }
            const keys = shortcuts.nameOf(event.key, event.modifiers);
            if (keys)
                finish(keys);
        }

        width: 210
        height: 36
        radius: 10
        color: theme.field
        border.color: recording ? theme.accent : theme.outline
        border.width: recording ? 2 : 1
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Shortcut: %1").arg(shortcutField.value || qsTr("not set"))
        onRecordingChanged: shortcuts.record(recording)
        onActiveFocusChanged: {
            if (!activeFocus)
                recording = false;
        }
        Keys.onPressed: event => recording ? recordPress(event) : startOnPress(event)
        Component.onDestruction: {
            if (recording)
                shortcuts.record(false);
        }

        Timer {
            interval: box.daemonStopsListeningMs - 500
            running: box.recording
            onTriggered: box.recording = false
        }

        CenteredText {
            anchors.centerIn: parent
            width: parent.width - 20
            text: shortcutField.shownText()
            color: box.showsShortcut ? theme.text : theme.faintText
            font.weight: box.showsShortcut ? Font.DemiBold : Font.Normal
        }

        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: {
                box.forceActiveFocus();
                box.recording = true;
            }
        }

        FocusRing {
            shown: box.activeFocus && !box.recording
        }
    }
}
