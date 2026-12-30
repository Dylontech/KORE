import QtQuick
import QtQuick.Shapes

// Provisional 2D avatar. Only transforms and opacity change on each tick.
Item {
    id: core
    property string mood: "idle"
    property bool running: true
    property var mouth  // It has none.
    property Theme colors
    property real phase: 0  // seconds of animation, scaled by mood
    readonly property color neon: mood === "offline" ? colors.muted
        : mood === "approval" ? colors.danger : mood === "listening" ? colors.secondary : colors.accent
    readonly property real speed: ({thinking: 3, listening: 1.8, approval: 1.2, offline: 0.3})[mood] || 0.7
    readonly property real size: Math.min(width * 0.56, height * 0.32)
    readonly property real pulse: 0.5 + 0.5 * Math.sin(phase * 2)

    Timer {
        // About 15 FPS at rest and 30 while something is happening.
        interval: core.mood === "idle" || core.mood === "offline" ? 66 : 33
        repeat: true
        running: core.running
        onTriggered: core.phase += interval / 1000 * core.speed
    }

    // Perspective floor, static.
    Shape {
        anchors.fill: parent
        opacity: 0.16
        ShapePath {
            id: grid
            readonly property real horizon: core.height * 0.62
            strokeColor: core.colors.secondary
            strokeWidth: 1
            fillColor: "transparent"
            PathMultiline {
                paths: {
                    const lines = []
                    const depth = core.height - grid.horizon
                    for (let i = 0; i <= 8; ++i) {
                        const y = grid.horizon + depth * Math.pow(i / 8, 2)
                        lines.push([Qt.point(0, y), Qt.point(core.width, y)])
                    }
                    for (let i = -8; i <= 8; ++i)
                        lines.push([Qt.point(core.width / 2 + i * core.width * 0.06, grid.horizon),
                                    Qt.point(core.width / 2 + i * core.width * 0.28, core.height)])
                    return lines
                }
            }
        }
    }

    component Ring: Shape {
        id: ring
        property real extent: 1
        property real sweep: 90
        property real thickness: 2
        anchors.centerIn: parent
        width: core.size * extent
        height: width
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: core.neon
            strokeWidth: ring.thickness
            fillColor: "transparent"
            capStyle: ShapePath.FlatCap
            PathAngleArc {
                centerX: ring.width / 2; centerY: ring.height / 2
                radiusX: ring.width / 2 - 4; radiusY: radiusX
                startAngle: 0; sweepAngle: ring.sweep
            }
            PathAngleArc {
                moveToStart: true
                centerX: ring.width / 2; centerY: ring.height / 2
                radiusX: ring.width / 2 - 4; radiusY: radiusX
                startAngle: 180; sweepAngle: ring.sweep
            }
        }
    }

    Item {
        width: core.size
        height: core.size
        anchors.horizontalCenter: parent.horizontalCenter
        y: core.height * 0.42 - height / 2

        Shape {
            anchors.centerIn: parent
            width: core.size * 1.5
            height: width
            opacity: 0.18 + 0.12 * core.pulse
            ShapePath {
                strokeColor: "transparent"
                fillGradient: RadialGradient {
                    centerX: core.size * 0.75; centerY: centerX
                    focalX: centerX; focalY: centerY
                    centerRadius: core.size * 0.75
                    GradientStop { position: 0; color: core.neon }
                    GradientStop { position: 1; color: Qt.rgba(core.neon.r, core.neon.g, core.neon.b, 0) }
                }
                PathRectangle { width: core.size * 1.5; height: core.size * 1.5 }
            }
        }
        Ring { extent: 1; sweep: 130; thickness: 1.5; rotation: core.phase * 18; opacity: 0.6 }
        Ring { extent: 0.86; sweep: 50; thickness: 5; rotation: -core.phase * 32; opacity: 0.75 }
        Ring { extent: 0.7; sweep: 165; thickness: 1; rotation: core.phase * 50; opacity: 0.6 }
        Text {
            anchors.centerIn: parent
            text: "K"
            color: core.neon
            opacity: 0.75 + 0.25 * core.pulse
            font.family: core.colors.mono
            font.pixelSize: core.size * 0.32
            font.bold: true
        }
    }
}
