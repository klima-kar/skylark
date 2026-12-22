import QtQuick

Setting {
    id: setting

    required property string name
    property bool audible: false
    property alias from: slider.from
    property alias to: slider.to
    property alias step: slider.step
    property alias format: slider.format

    ValueSlider {
        id: slider

        value: settings.values[setting.name]
        onPicked: value => {
            if (setting.audible)
                service.setAndHear(setting.name, value);
            else
                settings.set(setting.name, value);
        }
    }
}
