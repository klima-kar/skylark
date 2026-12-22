import QtQuick

Setting {
    id: setting

    required property string action
    property string description: ""
    readonly property string name: "shortcut_" + action
    readonly property string error: (service.status.shortcut_errors || {})[action] || ""

    failed: !!error
    note: error || description

    ShortcutField {
        value: settings.values[setting.name]
        onPicked: keys => settings.set(setting.name, keys)
    }
}
