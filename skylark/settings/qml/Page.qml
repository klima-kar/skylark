import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Flickable {
    id: page

    default property alias content: column.data
    property string title: ""
    property string subtitle: ""
    readonly property Item focusedItem: Window.activeFocusItem
    readonly property int focusMargin: 40

    signal pageRequested(string id)

    function decimal(value, digits) {
        return value.toFixed(digits).replace(".", app.decimalPoint);
    }

    function percent(value) {
        return Math.round(value * 100) + "%";
    }

    function contains(item) {
        for (let ancestor = item; ancestor; ancestor = ancestor.parent) {
            if (ancestor === column)
                return true;
        }
        return false;
    }

    function scrollTo(item) {
        const top = item.mapToItem(column, 0, 0).y + column.y - focusMargin;
        const bottom = top + item.height + 2 * focusMargin;
        if (top < contentY)
            contentY = Math.max(0, top);
        else if (bottom > contentY + height)
            contentY = Math.min(contentHeight - height, bottom - height);
    }

    contentHeight: column.implicitHeight + 80
    boundsBehavior: Flickable.StopAtBounds
    clip: true
    onFocusedItemChanged: {
        if (contentHeight > height && contains(focusedItem))
            scrollTo(focusedItem);
    }

    ScrollBar.vertical: ScrollBar {
        id: scrollBar

        policy: page.contentHeight > page.height ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff

        contentItem: Rectangle {
            implicitWidth: 6
            radius: 3
            color: theme.faintText
            opacity: scrollBar.active ? 0.6 : 0.25
        }
    }

    ColumnLayout {
        id: column

        x: Math.max(36, (page.width - width) / 2)
        y: 34
        width: Math.min(page.width - 72, 760)
        spacing: 26

        ColumnLayout {
            Layout.fillWidth: true
            visible: !!page.title
            spacing: 4

            WrappedText {
                text: page.title
                font.pixelSize: 27
                font.weight: Font.DemiBold
                font.letterSpacing: -0.4
            }

            WrappedText {
                visible: !!page.subtitle
                text: page.subtitle
                color: theme.faintText
                font.pixelSize: 14
                lineHeight: 1.2
            }
        }
    }
}
