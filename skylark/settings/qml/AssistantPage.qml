import QtQuick

Page {
    id: page

    title: qsTr("Assistant")
    subtitle: qsTr("You say what to do, and it opens, clicks, searches and answers. It works through T3 Code, on your own subscription.")

    component AssistantGroup: Group {
        enabled: settings.values.assistant_enabled
        opacity: enabled ? 1 : 0.5
    }

    Group {
        ToggleSetting {
            name: "assistant_enabled"
            title: qsTr("Voice assistant")
            note: settings.values.assistant_enabled ? "" : qsTr("Off: the program only dictates.")
        }
    }

    AssistantGroup {
        title: qsTr("Who answers")

        Setting {
            title: qsTr("Provider")
            note: assistant.limitation

            Choice {
                options: assistant.providers
                value: settings.values.assistant_provider
                onPicked: id => assistant.pickProvider(id)
            }
        }

        Setting {
            title: qsTr("Model")
            note: qsTr("A fast model answers in a few seconds. It hands harder things to a stronger one anyway.")

            Choice {
                options: assistant.models
                value: settings.values.assistant_model
                onPicked: id => assistant.pickModel(id)
            }
        }

        Repeater {
            model: assistant.modelOptions

            ModelOptionSetting {
                required property var modelData

                option: modelData
            }
        }
    }

    AssistantGroup {
        title: qsTr("Behaviour")

        ToggleSetting {
            name: "quick_commands"
            title: qsTr("Simple commands at once")
            note: qsTr("“Scroll down”, “close the window”, “quieter” are done by the program itself, without waiting for the model.")
        }

        ToggleSetting {
            name: "hud"
            title: qsTr("Bar at the top of the screen")
            note: qsTr("Shows what it heard and what it is doing.")
        }

        SliderSetting {
            name: "assistant_confirm_seconds"
            title: qsTr("Time to change your mind")
            note: qsTr("How long “Cancel” waits before the command goes out.")
            from: 0
            to: 10
            step: 1
            format: seconds => seconds ? seconds + " s" : qsTr("at once")
        }

        WordsSetting {
            name: "assistant_vocabulary"
            title: qsTr("Words from your commands")
            note: qsTr("They help when it mishears names. It knows the names of your pages without this.")
        }

        Setting {
            title: qsTr("About you and your computers")
            note: qsTr("Projects, machines and names that dictation gets wrong. A plain text file, only on this computer.")

            ActionButton {
                text: qsTr("Open")
                onClicked: app.open("about_me")
            }
        }
    }

    AssistantGroup {
        title: qsTr("Advanced")

        Setting {
            title: qsTr("A model that is not on the list")
            note: qsTr("Its name exactly as in T3 Code.")

            Field {
                placeholderText: qsTr("e.g. %1").arg("claude-haiku-5-5")
                onPicked: text => {
                    assistant.pickModel(text);
                    clear();
                }
            }
        }

        Setting {
            controlBelow: true
            title: qsTr("The assistant's folder")
            note: qsTr("T3 Code knows the assistant's project by this path.")

            Field {
                width: parent.width
                neverEmpty: true
                value: settings.values.assistant_project
                font.family: app.fixedWidthFont
                font.pixelSize: 13
                onPicked: text => settings.set("assistant_project", text.trim())
            }
        }
    }
}
