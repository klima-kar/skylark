import QtQuick

Page {
    id: page

    readonly property bool speaks: settings.values.tts_enabled
    readonly property var sortedVoices: voices.all.slice().sort(spokenLanguageFirst)
    readonly property var downloadableVoices: sortedVoices.filter(voice => !voice.installed)

    function spokenLanguageFirst(a, b) {
        const isSpoken = voice => voice.code === voices.chosen.language;
        return isSpoken(b) - isSpoken(a) || a.language.localeCompare(b.language) || a.label.localeCompare(b.label);
    }

    function voiceOptions() {
        const firstOf = code => voices.all.find(voice => voice.code === code);
        const matching = firstOf(voices.chosen.language) || firstOf("en");
        const installed = sortedVoices.filter(voice => voice.installed);
        return [
            { id: "", label: qsTr("To match the language (%1)").arg(matching.label) },
            ...installed.map(voice => ({ id: voice.id, label: voice.label + " · " + voice.language }))
        ];
    }

    function whoSpeaks() {
        if (!settings.values.assistant_enabled)
            return qsTr("The assistant is off, so there is nobody to speak.");
        return speaks ? "" : qsTr("The answers are only on the screen.");
    }

    function voiceState() {
        const download = jobs.busy[voices.chosen.name];
        if (!service.status.alive)
            return qsTr("The service is not running, so you cannot listen now.");
        if (download)
            return qsTr("Downloading: %1").arg(download);
        return voices.chosen.installed
            ? qsTr("You will hear a sample when you choose.")
            : qsTr("This voice is not on the disk yet.");
    }

    title: qsTr("Voice")
    subtitle: qsTr("What the assistant says aloud, and how.")

    Group {
        ToggleSetting {
            name: "tts_enabled"
            title: qsTr("The assistant speaks aloud")
            note: page.whoSpeaks()
        }

        SegmentsSetting {
            visible: page.speaks
            name: "speak_replies"
            title: qsTr("When it speaks")
            note: settings.values.speak_replies === "always"
                ? qsTr("After every command it has worked on.")
                : qsTr("When you would miss something: an answer, a problem, a question.")
            options: [
                { id: "needed", label: qsTr("When needed") },
                { id: "always", label: qsTr("Always") }
            ]
        }

        Setting {
            visible: page.speaks
            title: qsTr("Voice")
            note: page.voiceState()

            Row {
                spacing: 8

                Choice {
                    width: 270
                    options: page.voiceOptions()
                    value: voices.chosen.id
                    onPicked: id => voices.pick(id)
                }

                ActionButton {
                    enabled: !!service.status.alive && !service.status.speaking && voices.chosen.installed
                    text: service.status.speaking ? qsTr("Speaking…") : qsTr("Listen")
                    onClicked: service.tell("voice_sample")
                }
            }
        }

        SliderSetting {
            visible: page.speaks
            name: "tts_speed"
            title: qsTr("Speed")
            audible: true
            from: 0.75
            to: 3
            step: 0.05
            format: speed => page.decimal(speed, 2) + "×"
        }

        SliderSetting {
            visible: page.speaks
            name: "tts_volume"
            title: qsTr("Volume")
            audible: true
            from: 0.1
            to: 1
            step: 0.05
            format: page.percent
        }
    }

    Group {
        visible: page.speaks && page.downloadableVoices.length > 0
        title: qsTr("More voices")

        Repeater {
            model: page.downloadableVoices

            Setting {
                id: voice

                required property var modelData

                title: modelData.label
                note: modelData.language + " · 63 MB"

                ActionButton {
                    enabled: !jobs.busy[voice.modelData.id]
                    text: jobs.busy[voice.modelData.id] || qsTr("Download and use")
                    onClicked: voices.download(voice.modelData.id)
                }
            }
        }
    }
}
