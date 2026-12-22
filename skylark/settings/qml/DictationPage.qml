import QtQuick

Page {
    id: page

    readonly property bool assistantHasMouseButton: settings.values.assistant_enabled && !!mouseButton.connected
    readonly property var modifiers: [
        { id: "ctrl", label: "Ctrl" },
        { id: "shift", label: "Shift" },
        { id: "alt", label: "Alt" }
    ]

    function duration(seconds) {
        if (seconds < 60)
            return seconds + " s";
        return decimal(seconds / 60, seconds % 60 ? 1 : 0) + " min";
    }

    title: qsTr("Dictation")
    subtitle: qsTr("How you start speaking, and what happens to the text.")

    Group {
        title: qsTr("Keyboard shortcuts")

        ShortcutSetting {
            action: "dictate"
            title: qsTr("Dictate")
            description: qsTr("The text is typed where the cursor is.")
        }

        ShortcutSetting {
            visible: settings.values.assistant_enabled
            action: "new"
            title: qsTr("New command for the assistant")
            description: qsTr("Starts a new conversation.")
        }

        ShortcutSetting {
            visible: settings.values.assistant_enabled
            action: "continue"
            title: qsTr("Go on")
            description: qsTr("Adds to the last conversation, also while the assistant works.")
        }

        Setting {
            title: qsTr("How it works")
            note: settings.values.shortcut_hold
                ? qsTr("You speak as long as you hold the keys.")
                : qsTr("The first press starts, the second ends.")

            Segments {
                options: [
                    { id: "hold", label: qsTr("Hold") },
                    { id: "tap", label: qsTr("Start / stop") }
                ]
                value: settings.values.shortcut_hold ? "hold" : "tap"
                onPicked: id => settings.set("shortcut_hold", id === "hold")
            }
        }
    }

    Group {
        title: qsTr("Mouse button")

        Setting {
            title: qsTr("Any mouse")
            note: qsTr("Let a side button press one of the shortcuts above: System Settings → Mouse → additional buttons.")

            ActionButton {
                text: qsTr("Open")
                onClicked: app.openMouseSettings()
            }
        }

        SolaarSetting {
            visible: mouseButton.usesSolaar
        }

        SegmentsSetting {
            visible: page.assistantHasMouseButton
            name: "assistant_new_key"
            title: qsTr("New command for the assistant")
            note: qsTr("This key held together with the mouse button.")
            options: page.modifiers
        }

        SegmentsSetting {
            visible: page.assistantHasMouseButton
            name: "assistant_continue_key"
            title: qsTr("Go on")
            options: page.modifiers
        }
    }

    Group {
        title: qsTr("Text")

        ChoiceSetting {
            name: "language"
            title: qsTr("You speak")
            options: choices.spokenLanguages
            placeholder: ""
        }

        WordsSetting {
            name: "vocabulary"
            title: qsTr("Your names and terms")
            note: qsTr("Words to be written exactly like this. A few, up to a dozen or so, are enough.")
        }

        Setting {
            controlBelow: true
            title: qsTr("Style hint")
            note: qsTr("Whisper copies the spelling and punctuation of this sentence. Empty: the one in grey.")

            Field {
                width: parent.width
                value: settings.styleHint.own
                placeholderText: settings.styleHint.default
                onPicked: text => settings.set("prompt", text)
            }
        }

        ChoiceSetting {
            name: "stream"
            title: qsTr("Type while I speak")
            note: qsTr("Every pause ends a phrase, which is typed at once. With a shortcut held on the keyboard the text waits until you let go.")
            options: [
                { id: "gpu", label: qsTr("On the graphics card only") },
                { id: "always", label: qsTr("Always") },
                { id: "never", label: qsTr("Never") }
            ]
        }

        ToggleSetting {
            name: "trailing_space"
            title: qsTr("Space at the end")
            note: qsTr("The next dictation joins on without corrections.")
        }
    }

    Group {
        title: qsTr("Recording")

        ChoiceSetting {
            name: "microphone"
            title: qsTr("Microphone")
            options: choices.microphones
            placeholder: qsTr("System default")
        }

        ToggleSetting {
            name: "sounds"
            title: qsTr("Sound at the start and at the end")
        }

        SliderSetting {
            visible: settings.values.sounds
            name: "sound_volume"
            title: qsTr("Loudness of the sounds")
            audible: true
            from: 0.05
            to: 1
            step: 0.05
            format: page.percent
        }

        SliderSetting {
            name: "max_record_seconds"
            title: qsTr("Longest recording")
            from: 30
            to: 600
            step: 30
            format: page.duration
        }
    }
}
