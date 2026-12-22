import QtQuick

Setting {
    id: setting

    required property string name

    Toggle {
        checked: settings.values[setting.name]
        onPicked: on => settings.set(setting.name, on)
    }
}
