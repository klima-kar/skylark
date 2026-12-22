import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    title: "Głos"
    sub: "Asystent odzywa się tylko wtedy, gdy ma coś do powiedzenia: odpowiedź, kłopot albo pytanie."

    Group {
        Setting {
            title: "Asystent mówi na głos"
            note: p.v.tts_enabled ? "" : "Odpowiedzi widać tylko na ekranie."
            Toggle { checked: p.v.tts_enabled; onPicked: on => app.set("tts_enabled", on) }
        }
        Setting {
            visible: p.v.tts_enabled; title: "Tempo"
            Slide { from: 0.75; to: 3; step: 0.05; value: p.v.tts_speed; show: v => v.toFixed(2).replace(".", ",") + "×"; onMoved: v => app.setAndHear("tts_speed", v) }
        }
        Setting {
            visible: p.v.tts_enabled; title: "Głośność"
            Slide { from: 0.1; to: 1; step: 0.05; value: p.v.tts_volume; show: v => Math.round(v * 100) + "%"; onMoved: v => app.setAndHear("tts_volume", v) }
        }
        Setting {
            visible: p.v.tts_enabled; title: "Próbka"
            Btn { text: "Posłuchaj"; enabled: !!app.status.alive && !app.status.speaking; onClicked: app.tell("voice_sample") }
        }
    }

    Group {
        title: "Głosy"
        enabled: p.v.tts_enabled; opacity: enabled ? 1 : 0.5
        Repeater {
            model: app.voices
            Setting {
                required property var modelData
                title: modelData.label
                note: modelData.lang
                Row {
                    Text { rightPadding: 4; height: 36; verticalAlignment: Text.AlignVCenter; visible: modelData.id === app.voice && modelData.installed; text: "Wybrany"; color: p.theme.good; font.weight: Font.DemiBold }
                    Btn { visible: modelData.installed && modelData.id !== app.voice; text: "Wybierz"; onClicked: app.pickVoice(modelData.id) }
                    Btn {
                        visible: !modelData.installed; enabled: !app.busy[modelData.id]
                        text: app.busy[modelData.id] || "Pobierz"; onClicked: app.download("voice", modelData.id)
                    }
                }
            }
        }
    }
}
