import QtQuick

Rectangle {
    id: item

    property string label: ""
    property string worstProblem: ""
    property bool current: false

    signal chosen

    function fill() {
        if (current)
            return "#33FFFFFF";
        return pointer.hovered ? "#17FFFFFF" : "transparent";
    }

    height: 38
    radius: 10
    color: fill()
    border.width: activeFocus ? 2 : 0
    border.color: "white"
    activeFocusOnTab: true
    Accessible.role: Accessible.PageTab
    Accessible.name: label
    Accessible.selected: current
    Keys.onReturnPressed: chosen()
    Keys.onSpacePressed: chosen()

    Text {
        anchors.verticalCenter: parent.verticalCenter
        x: 14
        width: parent.width - 28 - (problemDot.visible ? 18 : 0)
        text: item.label
        color: "white"
        opacity: item.current ? 1 : 0.86
        font.weight: item.current ? Font.DemiBold : Font.Normal
        elide: Text.ElideRight
    }

    Rectangle {
        id: problemDot

        anchors {
            right: parent.right
            rightMargin: 14
            verticalCenter: parent.verticalCenter
        }
        width: 9
        height: 9
        radius: 5
        visible: !!item.worstProblem
        color: item.worstProblem === "fail" ? "#FF7B7B" : "#FFC45C"
    }

    PointingHand {
        id: pointer
    }

    TapHandler {
        onTapped: item.chosen()
    }
}
