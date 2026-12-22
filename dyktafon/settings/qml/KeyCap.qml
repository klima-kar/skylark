import QtQuick

// Click, then press the shortcut. Backspace clears it, Esc leaves it as it was.
Row {
    id: k
    property var theme: app.theme
    property string value: ""
    signal picked(string keys)
    spacing: 8
    Rectangle {
        id: box
        width: 210; height: 36; radius: 10
        color: k.theme.field
        border.color: activeFocus ? k.theme.accent : k.theme.line
        border.width: activeFocus ? 2 : 1
        activeFocusOnTab: true
        onActiveFocusChanged: app.recordKeys(activeFocus)
        // The daemon gives KDE its shortcuts back after 10 s: stop waiting a little sooner.
        Timer { interval: 9500; running: box.activeFocus; onTriggered: box.focus = false }
        Component.onDestruction: app.recordKeys(false)
        Accessible.role: Accessible.Button
        Accessible.name: "Skrót: " + (k.value || "brak")
        Text {
            anchors.centerIn: parent
            text: box.activeFocus ? "Naciśnij skrót…" : k.value ? k.value.split("+").join("  +  ") : "Kliknij, żeby ustawić"
            color: box.activeFocus || !k.value ? k.theme.soft : k.theme.ink
            font.weight: k.value && !box.activeFocus ? Font.DemiBold : Font.Normal
        }
        MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: box.forceActiveFocus() }
        Keys.onPressed: e => {
            if (e.key === Qt.Key_Tab && !e.modifiers) return
            e.accepted = true
            if (e.key === Qt.Key_Escape) { box.focus = false; return }
            if (e.key === Qt.Key_Backspace && !e.modifiers) { k.picked(""); box.focus = false; return }
            var name = app.keyName(e.key, e.modifiers)
            if (name) { k.picked(name); box.focus = false }
        }
    }
    Btn { text: "Usuń"; quiet: true; visible: !!k.value; onClicked: k.picked("") }
}
