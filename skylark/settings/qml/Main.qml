import QtQuick
import QtQuick.Controls.Basic

ApplicationWindow {
    id: window

    property string page: app.firstPage || "start"
    readonly property var pages: [
        { id: "start", label: qsTr("Start"), file: "StartPage.qml" },
        { id: "dictation", label: qsTr("Dictation"), file: "DictationPage.qml" },
        { id: "model", label: qsTr("Speech recognition"), file: "RecognitionPage.qml" },
        { id: "assistant", label: qsTr("Assistant"), file: "AssistantPage.qml" },
        { id: "voice", label: qsTr("Voice"), file: "VoicePage.qml" },
        { id: "screen", label: qsTr("Screen and privacy"), file: "ScreenPage.qml" },
        { id: "memory", label: qsTr("Pages and memory"), file: "MemoryPage.qml" },
        { id: "health", label: qsTr("Diagnostics"), file: "DiagnosticsPage.qml" }
    ]

    width: 1060
    height: 760
    minimumWidth: 860
    minimumHeight: 560
    visible: true
    title: app.title
    color: theme.background
    font.pixelSize: 14

    Sidebar {
        id: sidebar

        width: 232
        height: parent.height
        pages: window.pages
        currentPage: window.page
        onPageRequested: id => window.page = id
    }

    Loader {
        id: loader

        anchors {
            left: sidebar.right
            right: parent.right
            top: parent.top
            bottom: parent.bottom
        }
        source: window.pages.find(page => page.id === window.page).file
        onLoaded: fadeIn.restart()

        NumberAnimation {
            id: fadeIn

            target: loader
            property: "opacity"
            from: 0
            to: 1
            duration: 160
        }
    }

    Connections {
        target: loader.item

        function onPageRequested(id) {
            window.page = id;
        }
    }

    Toast {
        id: toast

        anchors {
            bottom: parent.bottom
            bottomMargin: 24
            horizontalCenter: loader.horizontalCenter
        }
        availableWidth: loader.width
    }

    Connections {
        target: jobs

        function onSaid(text, isProblem) {
            toast.show(text, isProblem);
        }
    }

    Shortcut {
        sequences: ["Ctrl+W", "Ctrl+Q"]
        onActivated: window.close()
    }
}
