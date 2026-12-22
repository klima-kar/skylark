import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    // The voices of the language spoken come first.
    readonly property var sorted: app.voices.slice().sort((a, b) => (b.code === app.voice.language) - (a.code === app.voice.language) || a.lang.localeCompare(b.lang) || a.label.localeCompare(b.label))
    readonly property var own: app.voices.find(m => m.code === app.voice.language) || app.voices.find(m => m.code === "en")
    readonly property var ready: [{ id: "", label: qsTr("To match the language (%1)").arg(own.label) }]
        .concat(sorted.filter(m => m.installed).map(m => ({ id: m.id, label: m.label + " · " + m.lang })))
    readonly property var more: sorted.filter(m => !m.installed)
    title: qsTr("Voice")
    sub: qsTr("What the assistant says aloud, and how.")

    Group {
        Setting {
            title: qsTr("The assistant speaks aloud")
            note: !p.v.assistant_enabled ? qsTr("The assistant is off, so there is nobody to speak.") : p.v.tts_enabled ? "" : qsTr("The answers are only on the screen.")
            Toggle { checked: p.v.tts_enabled; onPicked: on => app.set("tts_enabled", on) }
        }
        Setting {
            visible: p.v.tts_enabled; title: qsTr("When it speaks")
            note: p.v.speak_replies === "always" ? qsTr("After every command it has worked on.") : qsTr("When you would miss something: an answer, a problem, a question.")
            Segments {
                options: [{ id: "needed", label: qsTr("When needed") }, { id: "always", label: qsTr("Always") }]
                value: p.v.speak_replies; onPicked: id => app.set("speak_replies", id)
            }
        }
        Setting {
            visible: p.v.tts_enabled; title: qsTr("Voice")
            note: !app.status.alive ? qsTr("The service is not running, so you cannot listen now.")
                : app.busy[app.voice.name] ? qsTr("Downloading: %1").arg(app.busy[app.voice.name])
                : !app.voice.installed ? qsTr("This voice is not on the disk yet.") : qsTr("You will hear a sample when you choose.")
            Row {
                spacing: 8
                Choice { width: 270; options: p.ready; value: app.voice.id; onPicked: id => app.pickVoice(id) }
                Btn {
                    text: app.status.speaking ? qsTr("Speaking…") : qsTr("Listen")
                    enabled: !!app.status.alive && !app.status.speaking && app.voice.installed; onClicked: app.tell("voice_sample")
                }
            }
        }
        Setting {
            visible: p.v.tts_enabled; title: qsTr("Speed")
            Slide { from: 0.75; to: 3; step: 0.05; value: p.v.tts_speed; show: v => p.num(v, 2) + "×"; onMoved: v => app.setAndHear("tts_speed", v) }
        }
        Setting {
            visible: p.v.tts_enabled; title: qsTr("Volume")
            Slide { from: 0.1; to: 1; step: 0.05; value: p.v.tts_volume; show: v => p.percent(v); onMoved: v => app.setAndHear("tts_volume", v) }
        }
    }

    Group {
        title: qsTr("More voices")
        visible: p.v.tts_enabled && p.more.length > 0
        Repeater {
            model: p.more
            Setting {
                required property var modelData
                title: modelData.label
                note: modelData.lang + " · 63 MB"
                Btn {
                    enabled: !app.busy[modelData.id]
                    text: app.busy[modelData.id] || qsTr("Download and use"); onClicked: app.download("voice", modelData.id)
                }
            }
        }
    }
}
