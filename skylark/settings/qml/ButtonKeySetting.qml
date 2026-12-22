import QtQuick

Setting {
    id: setting

    required property string name

    function pick(key) {
        const names = ["dictate_key", "assistant_new_key", "assistant_continue_key"];
        const holder = names.find(other => other !== name && settings.values[other] === key);
        const given = settings.values[name];
        settings.set(name, key);
        if (holder)
            settings.set(holder, given);
    }

    Segments {
        options: [
            { id: "none", label: qsTr("Alone") },
            { id: "ctrl", label: "Ctrl" },
            { id: "shift", label: "Shift" },
            { id: "alt", label: "Alt" }
        ]
        value: settings.values[setting.name]
        onPicked: key => setting.pick(key)
    }
}
