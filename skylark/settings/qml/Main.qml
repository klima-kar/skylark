import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

ApplicationWindow {
    id: win
    property var theme: app.theme
    property string page: app.startPage || "start"
    readonly property var pages: [
        { id: "start", label: qsTr("Start"), file: "StartPage.qml" },
        { id: "dictation", label: qsTr("Dictation"), file: "DictationPage.qml" },
        { id: "model", label: qsTr("Speech recognition"), file: "ModelPage.qml" },
        { id: "assistant", label: qsTr("Assistant"), file: "AssistantPage.qml" },
        { id: "voice", label: qsTr("Voice"), file: "VoicePage.qml" },
        { id: "screen", label: qsTr("Screen and privacy"), file: "ScreenPage.qml" },
        { id: "memory", label: qsTr("Pages and memory"), file: "MemoryPage.qml" },
        { id: "health", label: qsTr("Diagnostics"), file: "HealthPage.qml" }
    ]
    // The worst that the checks found: "fail", "warn" or "".
    readonly property string trouble: ["fail", "warn"].find(s => app.checks.some(c => c.state === s)) || ""
    function go(id) { page = id }

    width: 1060; height: 760
    minimumWidth: 860; minimumHeight: 560
    visible: true
    title: app.title
    color: theme.bg
    font.pixelSize: 14

    // The sky before sunrise, with the way around the window written on it.
    Rectangle {
        id: side
        width: 232; height: parent.height
        gradient: Gradient {
            GradientStop { position: app.dawn[0].at; color: app.dawn[0].color }
            GradientStop { position: Math.max(0.55, 1 - 260 / side.height); color: app.dawn[1].color }
            GradientStop { position: Math.max(0.82, 1 - 100 / side.height); color: app.dawn[2].color }
            GradientStop { position: app.dawn[3].at; color: app.dawn[3].color }
        }
        Row {
            x: 22; y: 26; spacing: 12
            Mark { width: 34; height: 34; color: "white" }
            Text {
                text: app.name; color: "white"; font.pixelSize: 21; font.weight: Font.DemiBold; font.letterSpacing: -0.2
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Column {
            x: 12; y: 88; width: parent.width - 24; spacing: 2
            Repeater {
                model: win.pages
                Rectangle {
                    id: item
                    required property var modelData
                    readonly property bool on: win.page === modelData.id
                    width: parent.width; height: 38; radius: 10
                    color: on ? "#33FFFFFF" : hover.hovered ? "#17FFFFFF" : "transparent"
                    border.width: activeFocus ? 2 : 0; border.color: "white"
                    activeFocusOnTab: true
                    Accessible.role: Accessible.PageTab
                    Accessible.name: modelData.label
                    Accessible.selected: on
                    Keys.onReturnPressed: win.go(modelData.id)
                    Keys.onSpacePressed: win.go(modelData.id)
                    Text {
                        x: 14; width: parent.width - 28 - (dot.visible ? 18 : 0); elide: Text.ElideRight
                        anchors.verticalCenter: parent.verticalCenter
                        text: item.modelData.label; color: "white"; opacity: item.on ? 1 : 0.86
                        font.weight: item.on ? Font.DemiBold : Font.Normal
                    }
                    Rectangle {
                        id: dot
                        visible: item.modelData.id === "health" && !!win.trouble
                        anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter }
                        width: 9; height: 9; radius: 5; color: win.trouble === "fail" ? "#FF7B7B" : "#FFC45C"
                    }
                    HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: win.go(item.modelData.id) }
                }
            }
        }
        Column {
            x: 22; width: parent.width - 44; spacing: 2
            anchors.bottom: parent.bottom; anchors.bottomMargin: 20
            Text {
                width: parent.width; elide: Text.ElideRight; color: "#2A1533"; font.weight: Font.DemiBold
                text: !app.status.alive ? qsTr("Not running") : app.status.paused ? qsTr("Paused") : app.status.recording ? qsTr("Listening") : qsTr("Ready")
            }
            TapHandler { onTapped: win.go(app.status.alive ? "start" : "health") }
            Text { text: qsTr("version %1").arg(app.version); color: "#2A1533"; font.pixelSize: 12; opacity: 0.85 }
        }
    }

    Loader {
        id: loader
        anchors { left: side.right; right: parent.right; top: parent.top; bottom: parent.bottom }
        source: win.pages.find(p => p.id === win.page).file
        onLoaded: fade.restart()
        NumberAnimation { id: fade; target: loader; property: "opacity"; from: 0; to: 1; duration: 160 }
    }
    Connections {
        target: loader.item
        ignoreUnknownSignals: true
        function onGo(id) { win.go(id) }
    }

    // What just happened, for a moment.
    Rectangle {
        id: toast
        property bool bad: false
        anchors { bottom: parent.bottom; bottomMargin: 24; horizontalCenter: loader.horizontalCenter }
        width: Math.min(line.implicitWidth + 40, loader.width - 60); height: line.height + 22
        radius: 12; opacity: 0; visible: opacity > 0
        color: bad ? win.theme.bad : win.theme.main
        Text {
            id: line
            x: 20; y: 11; width: Math.min(implicitWidth, loader.width - 100)
            wrapMode: Text.WordWrap; textFormat: Text.PlainText
            color: toast.bad ? win.theme.badInk : win.theme.mainInk
        }
        SequentialAnimation {
            id: show
            NumberAnimation { target: toast; property: "opacity"; to: 1; duration: 120 }
            PauseAnimation { duration: toast.bad ? 6000 : 2400 }
            NumberAnimation { target: toast; property: "opacity"; to: 0; duration: 300 }
        }
    }
    Connections {
        target: app
        function onSaid(text, bad) { line.text = text; toast.bad = bad; show.restart() }
    }
    Shortcut { sequences: ["Ctrl+W", "Ctrl+Q"]; onActivated: win.close() }
}
