import QtQuick
import QtQuick.Layouts

Page {
    id: page

    readonly property var checksWorstFirst: [...withState("fail"), ...withState("warn"), ...withState("ok")]
    readonly property var stateLabels: ({
            ok: qsTr("Works"),
            warn: qsTr("Limited"),
            fail: qsTr("Does not work")
        })
    readonly property var stateColors: ({
            ok: theme.good,
            warn: theme.warning,
            fail: theme.bad
        })

    function withState(state) {
        return diagnostics.checks.filter(check => check.state === state);
    }

    function summary() {
        const failed = withState("fail").length;
        const limited = withState("warn").length;
        if (diagnostics.checking)
            return qsTr("Checking…");
        if (!diagnostics.checks.length)
            return qsTr("No results.");
        if (failed)
            return qsTr("To repair: %1.").arg(failed);
        return limited ? qsTr("It works. Could be better: %1.").arg(limited) : qsTr("Everything works.");
    }

    title: qsTr("Diagnostics")
    subtitle: summary()
    Component.onCompleted: diagnostics.check()

    Group {
        opacity: diagnostics.checking && diagnostics.checks.length ? 0.55 : 1

        Repeater {
            model: page.checksWorstFirst

            Setting {
                id: check

                required property var modelData

                title: modelData.title
                note: modelData.detail
                command: modelData.fix

                Text {
                    text: page.stateLabels[check.modelData.state]
                    color: page.stateColors[check.modelData.state]
                    font.weight: Font.DemiBold
                }
            }
        }

        Setting {
            visible: !diagnostics.checks.length
            title: diagnostics.checking ? qsTr("Checking…") : qsTr("No results.")
        }
    }

    Flow {
        Layout.fillWidth: true
        spacing: 8

        ActionButton {
            enabled: !diagnostics.checking
            primary: true
            text: diagnostics.checking ? qsTr("Checking…") : qsTr("Check again")
            onClicked: diagnostics.check()
        }

        ActionButton {
            enabled: !jobs.busy.service
            text: jobs.busy.service || qsTr("Restart the service")
            onClicked: service.restart()
        }

        ActionButton {
            text: qsTr("Log")
            onClicked: app.open("log")
        }

        ActionButton {
            text: qsTr("Settings file")
            onClicked: app.open("config")
        }

        ActionButton {
            text: qsTr("Manual")
            onClicked: app.open("readme")
        }
    }

    WrappedText {
        text: qsTr("Paste a repair into a terminal, or give it to your agent. The same list in a terminal: %1").arg("skylark doctor")
        color: theme.faintText
        font.pixelSize: 13
    }
}
