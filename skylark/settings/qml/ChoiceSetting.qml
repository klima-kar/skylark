import QtQuick

Setting {
    id: setting

    required property string name
    property alias options: choice.options
    property alias placeholder: choice.placeholder

    Choice {
        id: choice

        value: settings.values[setting.name]
        onPicked: id => settings.set(setting.name, id)
    }
}
