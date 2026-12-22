import QtQuick

Setting {
    id: setting

    readonly property bool canChoose: !mouseButton.connected && mouseButton.found.length > 0

    function explanation() {
        if (jobs.busy.mouse)
            return qsTr("Solaar is asking the devices. It can take a dozen or so seconds.");
        if (mouseButton.connected)
            return qsTr("You hold “%1” and speak.").arg(mouseButton.connected);
        if (canChoose)
            return qsTr("The button stops doing what it did until now.");
        return qsTr("A button that also works with Ctrl or Shift held. It dictates without a shortcut.");
    }

    title: qsTr("Logitech through Solaar")
    note: explanation()

    Row {
        spacing: 8

        Choice {
            width: 270
            visible: setting.canChoose
            enabled: !jobs.busy.mouse
            options: mouseButton.found
            placeholder: qsTr("Choose a button")
            onPicked: id => mouseButton.use(id)
        }

        ActionButton {
            visible: !setting.canChoose
            enabled: !jobs.busy.mouse
            text: jobs.busy.mouse || (mouseButton.connected ? qsTr("Disconnect") : qsTr("Find the buttons"))
            onClicked: mouseButton.connected ? mouseButton.giveBack() : mouseButton.find()
        }
    }
}
