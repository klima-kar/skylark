import QtQuick
import QtQuick.Layouts

Setting {
    default property alias fields: row.data

    controlBelow: true

    RowLayout {
        id: row

        width: parent.width
        spacing: 8
    }
}
