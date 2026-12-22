import QtQuick

Setting {
    id: setting

    required property string name

    controlBelow: true

    WordList {
        width: parent.width
        words: settings.values[setting.name]
        onPicked: words => settings.set(setting.name, words)
    }
}
