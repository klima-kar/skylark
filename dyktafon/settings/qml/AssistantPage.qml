import QtQuick
import QtQuick.Layouts

Page {
    id: p
    readonly property var v: app.values
    readonly property var thinking: ["effort", "reasoningEffort", "thought_level"]
    // T3 Code's own words, where we have better ones.
    readonly property var optionNames: ({ effort: qsTr("Thinking"), reasoningEffort: qsTr("Thinking"), thought_level: qsTr("Thinking"),
        serviceTier: qsTr("Service tier"), fastMode: qsTr("Fast mode") })
    readonly property var levels: ({ none: qsTr("None"), minimal: qsTr("Minimal"), low: qsTr("Little"), medium: qsTr("Medium"), high: qsTr("Much"),
        xhigh: qsTr("Very much"), max: qsTr("The most") })
    title: qsTr("Assistant")
    sub: qsTr("You say what to do, and it opens, clicks, searches and answers. It works through T3 Code, on your own subscription.")

    Group {
        Setting {
            title: qsTr("Voice assistant")
            note: p.v.assistant_enabled ? "" : qsTr("Off: the program only dictates.")
            Toggle { checked: p.v.assistant_enabled; onPicked: on => app.set("assistant_enabled", on) }
        }
    }

    Group {
        title: qsTr("Who answers")
        enabled: p.v.assistant_enabled; opacity: enabled ? 1 : 0.5
        Setting {
            title: qsTr("Provider")
            note: app.providerNote
            Choice { options: app.providers; value: p.v.assistant_provider; onPicked: id => app.pickProvider(id) }
        }
        Setting {
            title: qsTr("Model")
            note: qsTr("A fast model answers in a few seconds. It hands harder things to a stronger one anyway.")
            Choice { options: app.models; value: p.v.assistant_model; onPicked: id => app.pickModel(id) }
        }
        Repeater {
            model: app.modelOptions
            Setting {
                id: option
                required property var modelData
                readonly property bool yesNo: modelData.choices.length === 2 && modelData.choices.every(o => o.id === "true" || o.id === "false")
                title: p.optionNames[modelData.id] || modelData.label
                note: p.thinking.indexOf(modelData.id) >= 0 ? qsTr("The less, the faster. Little is best for a voice.") : ""
                Row {
                    Toggle { visible: option.yesNo; checked: option.modelData.value === "true"; onPicked: on => app.pickOption(option.modelData.id, "" + on) }
                    Choice {
                        visible: !option.yesNo
                        options: option.modelData.choices.map(o => ({ id: o.id, label: p.levels[o.id] || o.label }))
                        value: option.modelData.value; onPicked: id => app.pickOption(option.modelData.id, id)
                    }
                }
            }
        }
    }

    Group {
        title: qsTr("Behaviour")
        enabled: p.v.assistant_enabled; opacity: enabled ? 1 : 0.5
        Setting {
            title: qsTr("Simple commands at once")
            note: qsTr("“Scroll down”, “close the window”, “quieter” are done by the program itself, without waiting for the model.")
            Toggle { checked: p.v.quick_commands; onPicked: on => app.set("quick_commands", on) }
        }
        Setting {
            title: qsTr("Bar at the top of the screen")
            note: qsTr("Shows what it heard and what it is doing.")
            Toggle { checked: p.v.hud; onPicked: on => app.set("hud", on) }
        }
        Setting {
            title: qsTr("Time to change your mind")
            note: qsTr("How long “Cancel” waits before the command goes out.")
            Slide { from: 0; to: 10; step: 1; value: p.v.assistant_confirm_seconds; show: v => v ? v + " s" : qsTr("at once"); onMoved: v => app.set("assistant_confirm_seconds", v) }
        }
        Setting {
            below: true
            title: qsTr("Words from your commands")
            note: qsTr("They help when it mishears names. It knows the names of your pages without this.")
            Chips { width: parent.width; words: p.v.assistant_vocabulary; onChanged: w => app.set("assistant_vocabulary", w) }
        }
        Setting {
            title: qsTr("About you and your computers")
            note: qsTr("Projects, machines and names that dictation gets wrong. A plain text file, only on this computer.")
            Btn { text: qsTr("Open"); onClicked: app.open("about_me") }
        }
    }

    Group {
        title: qsTr("Advanced")
        enabled: p.v.assistant_enabled; opacity: enabled ? 1 : 0.5
        Setting {
            title: qsTr("A model that is not on the list")
            note: qsTr("Its name exactly as in T3 Code.")
            Field { placeholderText: qsTr("e.g. %1").arg("claude-haiku-5-5"); onDone: t => { app.pickModel(t); clear() } }
        }
        Setting {
            below: true
            title: qsTr("The assistant's folder")
            note: qsTr("T3 Code knows the assistant's project by this path.")
            Field { width: parent.width; keep: true; value: p.v.assistant_project; font.family: app.mono; font.pixelSize: 13; onDone: t => app.set("assistant_project", t.trim()) }
        }
    }
}
