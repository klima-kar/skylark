import QtQuick

// Click (or Enter), then press the shortcut. Backspace clears it, Esc leaves it as it was.
Row {
    id: k
    property var theme: app.theme
    property string value: ""
    signal picked(string keys)
    spacing: 8
    // Before the box, so that the boxes stand in one line at the edge.
    Btn { text: qsTr("Remove"); quiet: true; visible: !!k.value; onClicked: k.picked("") }
    Rectangle {
        id: box
        property bool recording: false
        function stop() { recording = false }
        width: 210; height: 36; radius: 10
        color: k.theme.field
        border.color: recording ? k.theme.accent : k.theme.stroke
        border.width: recording ? 2 : 1
        activeFocusOnTab: true
        onActiveFocusChanged: if (!activeFocus) stop()
        onRecordingChanged: app.recordKeys(recording)
        // The daemon gives KDE its shortcuts back after 10 s: stop waiting a little sooner.
        Timer { interval: 9500; running: box.recording; onTriggered: box.stop() }
        Component.onDestruction: if (recording) app.recordKeys(false)
        Accessible.role: Accessible.Button
        Accessible.name: qsTr("Shortcut: %1").arg(k.value || qsTr("not set"))
        Text {
            anchors.centerIn: parent; width: parent.width - 20; elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter
            text: box.recording ? qsTr("Press the shortcut…") : k.value ? k.value.split("+").join("  +  ") : qsTr("None. Click to set")
            color: box.recording || !k.value ? k.theme.soft : k.theme.ink
            font.weight: k.value && !box.recording ? Font.DemiBold : Font.Normal
        }
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: { box.forceActiveFocus(); box.recording = true } }
        Keys.onPressed: e => {
            if (!recording) {
                if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) { recording = true; e.accepted = true }
                return
            }
            if ((e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab) && !(e.modifiers & ~Qt.ShiftModifier)) return
            e.accepted = true
            if (e.key === Qt.Key_Escape) { stop(); return }
            if (e.key === Qt.Key_Backspace && !e.modifiers) { stop(); k.picked(""); return }
            var name = app.keyName(e.key, e.modifiers)
            if (name) { stop(); k.picked(name) }
        }
        Focus { shown: box.activeFocus && !box.recording }
    }
}
