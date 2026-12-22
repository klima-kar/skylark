import QtQuick
import QtQuick.Layouts

RowLayout {
    id: header

    property string wayToStart: ""
    readonly property var status: service.status
    readonly property bool working: !!status.stage || !!status.pending
    readonly property bool startsByHolding: settings.values.shortcut_hold || !settings.values.shortcut_dictate

    function headline() {
        if (!status.alive)
            return qsTr("The service is not running");
        if (status.recording)
            return qsTr("Speak, I am listening");
        if (status.paused)
            return qsTr("Paused");
        if (working)
            return qsTr("One moment…");
        return startsByHolding ? qsTr("Hold and speak") : qsTr("Press and speak");
    }

    function advice() {
        if (!status.alive)
            return qsTr("Start it to dictate.");
        if (!wayToStart)
            return qsTr("No shortcut is set. Choose one on the Dictation page.");
        const instruction = startsByHolding
            ? qsTr("Hold %1 and speak. The text appears where the cursor is.")
            : qsTr("Press %1, speak, press again. The text appears where the cursor is.");
        return instruction.arg(wayToStart);
    }

    Layout.fillWidth: true
    Layout.topMargin: 6
    spacing: 30

    ListeningBird {
        Layout.preferredWidth: 132
        Layout.preferredHeight: 132
        status: header.status
        working: header.working
    }

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 6

        WrappedText {
            text: header.headline()
            font.pixelSize: 30
            font.weight: Font.DemiBold
            font.letterSpacing: -0.5
        }

        WrappedText {
            text: header.advice()
            color: theme.faintText
            lineHeight: 1.25
        }

        Row {
            Layout.topMargin: 10
            spacing: 8

            ActionButton {
                visible: !header.status.alive
                enabled: !jobs.busy.service
                primary: true
                text: jobs.busy.service || qsTr("Start the service")
                onClicked: service.restart()
            }

            ActionButton {
                visible: !!header.status.alive && !header.status.paused
                primary: true
                text: header.status.recording ? qsTr("Finish") : qsTr("Start speaking")
                onClicked: service.tell("toggle")
            }

            ActionButton {
                visible: !!header.status.alive
                primary: !!header.status.paused
                text: header.status.paused ? qsTr("Resume") : qsTr("Pause")
                onClicked: service.tell("pause")
            }
        }
    }
}
