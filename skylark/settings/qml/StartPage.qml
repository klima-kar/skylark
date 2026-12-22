import QtQuick

Page {
    id: page

    readonly property string wayToStart: settings.values.shortcut_dictate.split("+").join(" + ") || mouseButtonToDictate()

    function mouseButtonToDictate() {
        const button = mouseButton.connected;
        const key = settings.values.assistant_enabled ? settings.values.dictate_key : "none";
        return button && key !== "none" ? key[0].toUpperCase() + key.slice(1) + " + " + button : button;
    }

    function labelOf(id, options) {
        const found = options.find(option => option.id === id);
        return found ? found.label : id;
    }

    function dictation() {
        const language = labelOf(settings.values.language, choices.spokenLanguages);
        return [wayToStart || qsTr("no shortcut"), language].join(" · ");
    }

    function recognition() {
        const status = service.status;
        if (!status.alive)
            return qsTr("The service is not running");
        if (status.active)
            return loadedModel(status);
        const loading = status.gpu === "loading" || status.cpu === "loading";
        return loading ? qsTr("Loading…") : qsTr("Asleep. It loads when you start speaking.");
    }

    function loadedModel(status) {
        const place = status.active === "gpu" ? qsTr("%1 on the graphics card") : qsTr("%1 on the processor");
        const model = place.arg(status.model);
        if (!status.unload_in_s)
            return model;
        const minutes = Math.max(1, Math.round(status.unload_in_s / 60));
        return model + qsTr(", frees the memory in %1 min").arg(minutes);
    }

    function assistantModel() {
        if (!settings.values.assistant_enabled)
            return qsTr("Off");
        const provider = labelOf(settings.values.assistant_provider, assistant.providers);
        const model = labelOf(settings.values.assistant_model, assistant.models);
        const namesItsProvider = model.includes(provider.split(" ")[0]);
        return namesItsProvider ? model : model + " · " + provider;
    }

    function voice() {
        if (!settings.values.tts_enabled)
            return qsTr("Off: the answers are only on the screen");
        const speed = qsTr("speed %1×").arg(decimal(settings.values.tts_speed, 2));
        const volume = qsTr("volume %1").arg(percent(settings.values.tts_volume));
        return [voices.chosen.label, speed, volume].join(" · ");
    }

    StatusHeader {
        wayToStart: page.wayToStart
    }

    Group {
        title: qsTr("Now")

        Setting {
            title: qsTr("Dictation")
            note: page.dictation()

            ActionButton {
                text: qsTr("Change")
                onClicked: page.pageRequested("dictation")
            }
        }

        Setting {
            title: qsTr("Speech recognition")
            note: page.recognition()

            Row {
                spacing: 4

                ActionButton {
                    visible: !!service.status.active
                    quiet: true
                    text: qsTr("Free the memory")
                    onClicked: service.tell("unload")
                }

                ActionButton {
                    text: qsTr("Change")
                    onClicked: page.pageRequested("model")
                }
            }
        }

        Setting {
            title: qsTr("Assistant")
            note: page.assistantModel()

            ActionButton {
                text: qsTr("Change")
                onClicked: page.pageRequested("assistant")
            }
        }

        Setting {
            title: qsTr("Voice")
            note: page.voice()

            ActionButton {
                text: qsTr("Change")
                onClicked: page.pageRequested("voice")
            }
        }
    }

    Group {
        title: qsTr("Language")

        ChoiceSetting {
            name: "ui_language"
            title: qsTr("Of the program")
            note: qsTr("This window, the tray and the messages.")
            options: choices.programLanguages
        }

        ChoiceSetting {
            name: "language"
            title: qsTr("You speak")
            note: settings.values.language === "auto"
                ? qsTr("Short commands are recognized better when the language is chosen.")
                : qsTr("The assistant's voice follows it.")
            options: choices.spokenLanguages
            placeholder: ""
        }
    }

    Group {
        title: qsTr("Said lately")

        Setting {
            visible: !service.history.length
            note: qsTr("Nothing yet. What you say will wait here to be copied.")
        }

        Repeater {
            model: service.history.slice(0, 8)

            Setting {
                id: utterance

                required property var modelData

                title: modelData.text
                note: modelData.time + (modelData.assistant ? " · " + qsTr("to the assistant") : "")

                ActionButton {
                    quiet: true
                    text: qsTr("Copy")
                    onClicked: app.copy(utterance.modelData.text)
                }
            }
        }
    }
}
