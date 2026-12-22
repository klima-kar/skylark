import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    readonly property var bad: app.status.shortcut_errors || ({})
    readonly property var modifiers: [{ id: "ctrl", label: "Ctrl" }, { id: "shift", label: "Shift" }, { id: "alt", label: "Alt" }]
    title: qsTr("Dictation")
    sub: qsTr("How you start speaking, and what happens to the text.")

    Group {
        title: qsTr("Keyboard shortcuts")
        Setting {
            title: qsTr("Dictate"); bad: !!p.bad.dictate
            note: p.bad.dictate || qsTr("The text is typed where the cursor is.")
            KeyCap { value: p.v.shortcut_dictate; onPicked: k => app.set("shortcut_dictate", k) }
        }
        Setting {
            visible: p.v.assistant_enabled
            title: qsTr("New command for the assistant"); bad: !!p.bad.new
            note: p.bad.new || qsTr("Starts a new conversation.")
            KeyCap { value: p.v.shortcut_new; onPicked: k => app.set("shortcut_new", k) }
        }
        Setting {
            visible: p.v.assistant_enabled
            title: qsTr("Go on"); bad: !!p.bad.continue
            note: p.bad.continue || qsTr("Adds to the last conversation, also while the assistant works.")
            KeyCap { value: p.v.shortcut_continue; onPicked: k => app.set("shortcut_continue", k) }
        }
        Setting {
            title: qsTr("How it works")
            note: p.v.shortcut_hold ? qsTr("You speak as long as you hold the keys.") : qsTr("The first press starts, the second ends.")
            Segments {
                options: [{ id: "hold", label: qsTr("Hold") }, { id: "tap", label: qsTr("Start / stop") }]
                value: p.v.shortcut_hold ? "hold" : "tap"; onPicked: id => app.set("shortcut_hold", id === "hold")
            }
        }
    }

    Group {
        title: qsTr("Mouse button")
        Setting {
            title: qsTr("Any mouse")
            note: qsTr("Let a side button press one of the shortcuts above: System Settings → Mouse → additional buttons.")
            Btn { text: qsTr("Open"); onClicked: app.openMouseSettings() }
        }
        // Only for those who have Solaar.
        Setting {
            visible: app.mouse.solaar
            title: qsTr("Logitech through Solaar")
            note: app.busy.mouse ? qsTr("Solaar is asking the devices. It can take a dozen or so seconds.")
                : app.mouse.button ? qsTr("You hold “%1” and speak.").arg(app.mouse.button)
                : app.mouse.found.length ? qsTr("The button stops doing what it did until now.")
                : qsTr("A button that also works with Ctrl or Shift held. It dictates without a shortcut.")
            Row {
                spacing: 8
                Choice {
                    visible: !app.mouse.button && app.mouse.found.length > 0; enabled: !app.busy.mouse
                    width: 270; options: app.mouse.found; none: qsTr("Choose a button"); onPicked: id => app.useButton(id)
                }
                Btn {
                    visible: !!app.mouse.button || !app.mouse.found.length; enabled: !app.busy.mouse
                    text: app.busy.mouse || (app.mouse.button ? qsTr("Disconnect") : qsTr("Find the buttons"))
                    onClicked: app.mouse.button ? app.useButton("") : app.findButtons()
                }
            }
        }
        Setting {
            visible: p.v.assistant_enabled && !!app.mouse.button
            title: qsTr("New command for the assistant")
            note: qsTr("This key held together with the mouse button.")
            Segments { options: p.modifiers; value: p.v.assistant_new_key; onPicked: id => app.set("assistant_new_key", id) }
        }
        Setting {
            visible: p.v.assistant_enabled && !!app.mouse.button
            title: qsTr("Go on")
            Segments { options: p.modifiers; value: p.v.assistant_continue_key; onPicked: id => app.set("assistant_continue_key", id) }
        }
    }

    Group {
        title: qsTr("Text")
        Setting {
            title: qsTr("You speak")
            Choice { options: app.languages; value: p.v.language; none: ""; onPicked: id => app.set("language", id) }
        }
        Setting {
            below: true
            title: qsTr("Your names and terms")
            note: qsTr("Words to be written exactly like this. A few, up to a dozen or so, are enough.")
            Chips { width: parent.width; words: p.v.vocabulary; onChanged: w => app.set("vocabulary", w) }
        }
        Setting {
            below: true
            title: qsTr("Style hint")
            note: qsTr("Whisper copies the spelling and punctuation of this sentence. Empty: the one in grey.")
            Field { width: parent.width; value: app.style.own; placeholderText: app.style.usual; onDone: t => app.set("prompt", t) }
        }
        Setting {
            title: qsTr("Type while I speak")
            note: qsTr("Every pause ends a phrase, which is typed at once. With a shortcut held on the keyboard the text waits until you let go.")
            Choice {
                options: [{ id: "gpu", label: qsTr("On the graphics card only") }, { id: "always", label: qsTr("Always") }, { id: "never", label: qsTr("Never") }]
                value: p.v.stream; onPicked: id => app.set("stream", id)
            }
        }
        Setting {
            title: qsTr("Space at the end")
            note: qsTr("The next dictation joins on without corrections.")
            Toggle { checked: p.v.trailing_space; onPicked: on => app.set("trailing_space", on) }
        }
    }

    Group {
        title: qsTr("Recording")
        Setting {
            title: qsTr("Microphone")
            Choice { options: app.microphones; value: p.v.microphone; none: qsTr("System default"); onPicked: id => app.set("microphone", id) }
        }
        Setting {
            title: qsTr("Sound at the start and at the end")
            Toggle { checked: p.v.sounds; onPicked: on => app.set("sounds", on) }
        }
        Setting {
            title: qsTr("Loudness of the sounds"); visible: p.v.sounds
            Slide { from: 0.05; to: 1; step: 0.05; value: p.v.sound_volume; show: v => p.percent(v); onMoved: v => app.setAndHear("sound_volume", v) }
        }
        Setting {
            title: qsTr("Longest recording")
            Slide {
                from: 30; to: 600; step: 30; value: p.v.max_record_seconds
                show: v => v < 60 ? v + " s" : p.num(v / 60, v % 60 ? 1 : 0) + " min"
                onMoved: v => app.set("max_record_seconds", v)
            }
        }
    }
}
