import QtQuick
import QtQuick.Shapes

// The logo's mark; `lift` moves the wings (-1 folded, 0 the logo, 1 raised).
Item {
    id: mark
    property color color: "white"
    property real lift: 0
    implicitWidth: 64
    implicitHeight: 64

    Item {
        width: 64; height: 64
        scale: mark.width / 64
        transformOrigin: Item.TopLeft
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath { fillColor: mark.color; strokeWidth: -1; PathSvg { path: app.wing(mark.lift) } }
            ShapePath { fillColor: mark.color; strokeWidth: -1; PathSvg { path: app.tail } }
            ShapePath { fillColor: mark.color; strokeWidth: -1; PathSvg { path: "M25.5 14.5a6.5 6.5 0 0 1 13 0v16a6.5 6.5 0 0 1 -13 0z" } }
        }
        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            transform: Scale { origin.x: 32; xScale: -1 }
            ShapePath { fillColor: mark.color; strokeWidth: -1; PathSvg { path: app.wing(mark.lift) } }
        }
    }
}
