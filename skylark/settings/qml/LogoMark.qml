import QtQuick
import QtQuick.Shapes

Item {
    id: mark

    property color color: "white"
    property real wingLift: 0
    readonly property int gridSize: 64
    readonly property string microphone: "M25.5 14.5a6.5 6.5 0 0 1 13 0v16a6.5 6.5 0 0 1 -13 0z"
    readonly property string wing: app.logoWing(wingLift)

    component FilledPath: ShapePath {
        property alias outline: svg.path

        strokeWidth: -1

        PathSvg {
            id: svg
        }
    }

    Item {
        width: mark.gridSize
        height: mark.gridSize
        scale: mark.width / mark.gridSize
        transformOrigin: Item.TopLeft

        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer

            FilledPath {
                outline: mark.wing
                fillColor: mark.color
            }

            FilledPath {
                outline: app.logoTail
                fillColor: mark.color
            }

            FilledPath {
                outline: mark.microphone
                fillColor: mark.color
            }
        }

        Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer

            transform: Scale {
                origin.x: mark.gridSize / 2
                xScale: -1
            }

            FilledPath {
                outline: mark.wing
                fillColor: mark.color
            }
        }
    }
}
