import QtQuick
import QtQuick.Shapes

// Two opposite corners are cut; the others stay square.
Item {
    id: panel
    property color color: "transparent"
    property color borderColor: "transparent"
    property real borderWidth: 1
    property real cut: 10
    readonly property real corner: Math.max(0, Math.min(cut, width / 2, height / 2))
    readonly property real inset: borderWidth / 2

    Shape {
        anchors.fill: parent
        z: -1
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            fillColor: panel.color
            strokeColor: panel.borderColor
            strokeWidth: panel.borderWidth
            joinStyle: ShapePath.MiterJoin
            startX: panel.inset; startY: panel.inset
            PathLine { x: panel.width - panel.corner; y: panel.inset }
            PathLine { x: panel.width - panel.inset; y: panel.corner }
            PathLine { x: panel.width - panel.inset; y: panel.height - panel.inset }
            PathLine { x: panel.corner; y: panel.height - panel.inset }
            PathLine { x: panel.inset; y: panel.height - panel.corner }
            PathLine { x: panel.inset; y: panel.inset }
        }
    }
}
