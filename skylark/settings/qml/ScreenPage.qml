import QtQuick

Page {
    id: page

    function monitorsNote() {
        if (!settings.values.screen_share)
            return qsTr("Seeing the screen is off: no monitor is shown to the assistant.");
        return monitors.all.length > 1
            ? qsTr("Click a monitor to switch it off. For the assistant it stops existing.")
            : "";
    }

    title: qsTr("Screen and privacy")
    subtitle: qsTr("What the assistant sees and touches. Sending, buying and deleting always need your consent.")

    Group {
        title: qsTr("What it sees")

        ToggleSetting {
            name: "screen_share"
            title: qsTr("Seeing the screen")
            note: qsTr("A picture of the monitor under the cursor goes with the command. The model gets it only when the assistant has to look.")
        }

        Setting {
            visible: monitors.all.length > 0
            controlBelow: true
            title: qsTr("Monitors")
            note: page.monitorsNote()

            MonitorMap {
                width: parent.width
                enabled: settings.values.screen_share
            }
        }

        ToggleSetting {
            name: "accessibility"
            title: qsTr("Names of the buttons in windows")
            note: qsTr("With them “click Log in” hits without guessing. After switching this on, restart your browser.")
        }
    }

    Group {
        title: qsTr("Browser")

        ChoiceSetting {
            name: "browser"
            title: qsTr("Open pages in")
            options: choices.browsers
        }

        ChoiceSetting {
            name: "search_engine"
            title: qsTr("Search the web with")
            options: choices.searchEngines
        }

        ToggleSetting {
            name: "browser_history"
            title: qsTr("Search the bookmarks and history")
            note: qsTr("The assistant finds pages by name. The model gets only the few best matches.")
        }
    }

    Group {
        title: qsTr("Recordings")

        SliderSetting {
            name: "keep_clips"
            title: qsTr("Keep the last recordings")
            note: qsTr("Useful to see why something was misheard. They stay on this computer.")
            from: 0
            to: 200
            step: 10
            format: count => count ? String(count) : qsTr("nothing")
        }

        Setting {
            title: qsTr("Folder with the recordings")

            ActionButton {
                text: qsTr("Open")
                onClicked: app.open("clips")
            }
        }
    }
}
