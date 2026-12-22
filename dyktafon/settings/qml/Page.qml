import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Flickable {
    id: p
    property var theme: app.theme
    property string title: ""
    property string sub: ""
    default property alias body: col.data
    function num(v, digits) { return v.toFixed(digits).replace(".", app.point) }
    function percent(v) { return Math.round(v * 100) + "%" }
    contentHeight: col.implicitHeight + 80
    boundsBehavior: Flickable.StopAtBounds
    clip: true
    // What the keyboard is on stays in sight.
    readonly property Item focused: Window.activeFocusItem
    onFocusedChanged: {
        for (var a = focused; a && a !== col; a = a.parent);
        if (!a || contentHeight <= height) return
        var y = focused.mapToItem(col, 0, 0).y + col.y
        if (y - 40 < contentY) contentY = Math.max(0, y - 40)
        else if (y + focused.height + 40 > contentY + height) contentY = Math.min(contentHeight - height, y + focused.height + 40 - height)
    }
    ScrollBar.vertical: ScrollBar {
        id: bar
        policy: p.contentHeight > p.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff
        contentItem: Rectangle { implicitWidth: 6; radius: 3; color: p.theme.soft; opacity: bar.active ? 0.6 : 0.25 }
    }
    ColumnLayout {
        id: col
        x: Math.max(36, (p.width - width) / 2); y: 34
        width: Math.min(p.width - 72, 760)
        spacing: 26
        ColumnLayout {
            Layout.fillWidth: true
            visible: !!p.title
            spacing: 4
            Text {
                Layout.fillWidth: true; wrapMode: Text.WordWrap
                text: p.title; color: p.theme.ink; font.pixelSize: 27; font.weight: Font.DemiBold; font.letterSpacing: -0.4
            }
            Text {
                Layout.fillWidth: true; visible: !!p.sub; text: p.sub; color: p.theme.soft
                font.pixelSize: 14; wrapMode: Text.WordWrap; lineHeight: 1.2
            }
        }
    }
}
