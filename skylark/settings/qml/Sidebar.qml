import QtQuick

Rectangle {
    id: sidebar

    property var pages: []
    property string currentPage: ""
    readonly property color textOnDawn: "#2A1533"

    signal pageRequested(string id)

    function serviceState() {
        if (!service.status.alive)
            return qsTr("Not running");
        if (service.status.paused)
            return qsTr("Paused");
        return service.status.recording ? qsTr("Listening") : qsTr("Ready");
    }

    gradient: Gradient {
        GradientStop {
            position: app.dawn[0].position
            color: app.dawn[0].color
        }

        GradientStop {
            position: Math.max(0.55, 1 - 260 / sidebar.height)
            color: app.dawn[1].color
        }

        GradientStop {
            position: Math.max(0.82, 1 - 100 / sidebar.height)
            color: app.dawn[2].color
        }

        GradientStop {
            position: app.dawn[3].position
            color: app.dawn[3].color
        }
    }

    Row {
        x: 22
        y: 26
        spacing: 12

        LogoMark {
            width: 34
            height: 34
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            text: app.name
            color: "white"
            font.pixelSize: 21
            font.weight: Font.DemiBold
            font.letterSpacing: -0.2
        }
    }

    Column {
        x: 12
        y: 88
        width: parent.width - 24
        spacing: 2

        Repeater {
            model: sidebar.pages

            SidebarItem {
                required property var modelData

                width: parent.width
                label: modelData.label
                current: sidebar.currentPage === modelData.id
                worstProblem: modelData.id === "health" ? diagnostics.worstProblem : ""
                onChosen: sidebar.pageRequested(modelData.id)
            }
        }
    }

    Column {
        anchors {
            bottom: parent.bottom
            bottomMargin: 20
        }
        x: 22
        width: parent.width - 44
        spacing: 2

        Text {
            width: parent.width
            text: sidebar.serviceState()
            color: sidebar.textOnDawn
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }

        Text {
            text: qsTr("version %1").arg(app.version)
            color: sidebar.textOnDawn
            opacity: 0.85
            font.pixelSize: 12
        }

        TapHandler {
            onTapped: sidebar.pageRequested(service.status.alive ? "start" : "health")
        }
    }
}
