import QtQuick

Setting {
    id: setting

    required property var option
    readonly property bool isThinking: ["effort", "reasoningEffort", "thought_level"].includes(option.id)
    readonly property bool isYesOrNo: option.choices.map(choice => choice.id).sort().join() === "false,true"
    readonly property var namedChoices: option.choices.map(choice => ({ id: choice.id, label: levels[choice.id] || choice.label }))
    readonly property var names: ({
            serviceTier: qsTr("Service tier"),
            fastMode: qsTr("Fast mode")
        })
    readonly property var levels: ({
            none: qsTr("None"),
            minimal: qsTr("Minimal"),
            low: qsTr("Little"),
            medium: qsTr("Medium"),
            high: qsTr("Much"),
            xhigh: qsTr("Very much"),
            max: qsTr("The most")
        })

    title: isThinking ? qsTr("Thinking") : names[option.id] || option.label
    note: isThinking ? qsTr("The less, the faster. Little is best for a voice.") : ""

    Row {
        Toggle {
            visible: setting.isYesOrNo
            checked: setting.option.value === "true"
            onPicked: on => assistant.pickOption(setting.option.id, String(on))
        }

        Choice {
            visible: !setting.isYesOrNo
            options: setting.namedChoices
            value: setting.option.value
            onPicked: id => assistant.pickOption(setting.option.id, id)
        }
    }
}
