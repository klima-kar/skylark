import QtQuick

Setting {
    id: setting

    required property string name
    property alias options: segments.options

    Segments {
        id: segments

        value: settings.values[setting.name]
        onPicked: id => settings.set(setting.name, id)
    }
}
