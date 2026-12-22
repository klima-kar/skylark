import QtQuick
import QtQuick.Layouts

Page {
    id: p
    signal go(string id)
    readonly property var st: app.status
    readonly property var v: app.values
    readonly property color tint: !st.alive || st.paused ? theme.soft
        : st.recording ? (st.kind === "new" ? theme.fresh : st.kind === "continue" ? theme.more : theme.accent)
        : st.stage || st.pending ? theme.work : theme.ink
    readonly property string way: v.shortcut_dictate.split("+").join(" + ") || app.mouse.button
    // It also waits for its model to load, while you speak.
    readonly property bool loading: st.gpu === "loading" || st.cpu === "loading"

    // The bird: it listens with its wings.
    RowLayout {
        Layout.fillWidth: true
        Layout.topMargin: 6
        spacing: 30
        Mark {
            id: bird
            property real t: 0
            readonly property real loud: Math.min(1, (p.st.level || 0) * 3)
            Layout.preferredWidth: 132; Layout.preferredHeight: 132
            color: p.tint
            lift: p.st.recording ? (0.2 + 0.8 * loud) * Math.sin(t * 2 * Math.PI) : p.st.paused || !p.st.alive ? -0.8 : 0
            Behavior on color { ColorAnimation { duration: 200 } }
            NumberAnimation on t { running: !!p.st.recording; from: 0; to: 1; duration: 620; loops: Animation.Infinite }
        }
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 6
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                font.pixelSize: 30; font.weight: Font.DemiBold; font.letterSpacing: -0.5
                color: p.theme.ink
                text: !p.st.alive ? qsTr("The service is not running") : p.st.recording ? qsTr("Speak, I am listening") : p.st.paused ? qsTr("Paused")
                    : p.st.stage || p.st.pending ? qsTr("One moment…") : p.v.shortcut_hold || !p.v.shortcut_dictate ? qsTr("Hold and speak") : qsTr("Press and speak")
            }
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap; lineHeight: 1.25
                color: p.theme.soft
                text: !p.st.alive ? qsTr("Start it to dictate.")
                    : !p.way ? qsTr("No shortcut is set. Choose one on the Dictation page.")
                    : p.v.shortcut_hold || !p.v.shortcut_dictate ? qsTr("Hold %1 and speak. The text appears where the cursor is.").arg(p.way)
                    : qsTr("Press %1, speak, press again. The text appears where the cursor is.").arg(p.way)
            }
            Row {
                Layout.topMargin: 10
                spacing: 8
                Btn { visible: !p.st.alive; primary: true; enabled: !app.busy.service; text: app.busy.service || qsTr("Start the service"); onClicked: app.restart() }
                Btn {
                    visible: !!p.st.alive && !p.st.paused; primary: true
                    text: p.st.recording ? qsTr("Finish") : qsTr("Start speaking"); onClicked: app.tell("toggle")
                }
                Btn { visible: !!p.st.alive; primary: !!p.st.paused; text: p.st.paused ? qsTr("Resume") : qsTr("Pause"); onClicked: app.tell("pause") }
            }
        }
    }

    Group {
        title: qsTr("Now")
        Setting {
            title: qsTr("Dictation")
            note: [p.way || qsTr("no shortcut"), (app.languages.find(l => l.id === p.v.language) || { label: p.v.language }).label].join(" · ")
            Btn { text: qsTr("Change"); onClicked: p.go("dictation") }
        }
        Setting {
            title: qsTr("Speech recognition")
            note: !p.st.alive ? qsTr("The service is not running")
                : p.st.active ? (p.st.active === "gpu" ? qsTr("%1 on the graphics card") : qsTr("%1 on the processor")).arg(p.st.model)
                    + (p.st.unload_in_s ? qsTr(", frees the memory in %1 min").arg(Math.max(1, Math.round(p.st.unload_in_s / 60))) : "")
                : p.loading ? qsTr("Loading…") : qsTr("Asleep. It loads when you start speaking.")
            Row {
                spacing: 4
                Btn { visible: !!p.st.active; quiet: true; text: qsTr("Free the memory"); onClicked: app.tell("unload") }
                Btn { text: qsTr("Change"); onClicked: p.go("model") }
            }
        }
        Setting {
            title: qsTr("Assistant")
            readonly property string who: app.providers.find(m => m.id === p.v.assistant_provider).label
            readonly property string model: app.models.find(m => m.id === p.v.assistant_model).label
            // "Claude Sonnet" already says whose it is.
            note: !p.v.assistant_enabled ? qsTr("Off") : model.indexOf(who.split(" ")[0]) >= 0 ? model : model + " · " + who
            Btn { text: qsTr("Change"); onClicked: p.go("assistant") }
        }
        Setting {
            title: qsTr("Voice")
            note: !p.v.tts_enabled ? qsTr("Off: the answers are only on the screen")
                : [app.voice.label, qsTr("speed %1×").arg(p.num(p.v.tts_speed, 2)), qsTr("volume %1").arg(p.percent(p.v.tts_volume))].join(" · ")
            Btn { text: qsTr("Change"); onClicked: p.go("voice") }
        }
    }

    Group {
        title: qsTr("Language")
        Setting {
            title: qsTr("Of the program")
            note: qsTr("This window, the tray and the messages.")
            Choice { options: app.programLanguages; value: p.v.ui_language; onPicked: id => app.set("ui_language", id) }
        }
        Setting {
            title: qsTr("You speak")
            note: p.v.language === "auto" ? qsTr("Short commands are recognized better when the language is chosen.") : qsTr("The assistant's voice follows it.")
            Choice { options: app.languages; value: p.v.language; none: ""; onPicked: id => app.set("language", id) }
        }
    }

    Group {
        title: qsTr("Said lately")
        Setting { visible: !app.history.length; note: qsTr("Nothing yet. What you say will wait here to be copied.") }
        Repeater {
            model: app.history.slice(0, 8)
            Setting {
                required property var modelData
                note: modelData.time + (modelData.assistant ? " · " + qsTr("to the assistant") : "")
                title: modelData.text
                Btn { quiet: true; text: qsTr("Copy"); onClicked: app.copy(modelData.text) }
            }
        }
    }
}
