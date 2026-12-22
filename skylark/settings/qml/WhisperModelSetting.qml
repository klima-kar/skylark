import QtQuick

Setting {
    id: setting

    required property var model
    property string diskSize: ""
    property string cardMemory: ""
    property bool usedOnCard: false
    property bool usedOnProcessor: false

    function uses() {
        const found = [];
        if (usedOnCard && settings.values.gpu_model === model.id)
            found.push(qsTr("graphics card"));
        else if (usedOnCard && settings.values.gpu_fallback_model === model.id)
            found.push(qsTr("card, when it is tight"));
        if (usedOnProcessor && settings.values.cpu_model === model.id)
            found.push(qsTr("processor"));
        return found.join(" · ");
    }

    function description() {
        const sizes = [qsTr("%1 GB on the disk").arg(diskSize), qsTr("%1 GB on the card").arg(cardMemory)];
        const facts = [model.character, ...sizes].join(" · ");
        const inUse = model.installed ? uses() : "";
        return inUse ? facts + "\n" + qsTr("In use: %1").arg(inUse) : facts;
    }

    title: model.label
    note: description()

    Row {
        Text {
            height: 36
            visible: setting.model.installed
            text: qsTr("Downloaded")
            color: theme.good
            font.weight: Font.DemiBold
            verticalAlignment: Text.AlignVCenter
        }

        ActionButton {
            visible: !setting.model.installed
            enabled: !jobs.busy[setting.model.id]
            text: jobs.busy[setting.model.id] || qsTr("Download")
            onClicked: recognition.download(setting.model.id)
        }
    }
}
