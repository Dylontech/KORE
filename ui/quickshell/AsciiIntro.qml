import QtQuick
import "AsciiRain.js" as AsciiRain

// Shown over the panel each time it opens: characters rain and form a K. It never takes the keyboard.
Item {
    id: intro
    required property Theme colors
    property bool running: false
    property real phase: 0  // seconds
    property double last: 0
    property var rain: null
    property var layers: null
    readonly property real glow: Math.max(0, Math.min(1, (phase - AsciiRain.formed) / 0.2))  // The rain ends, the K shines.

    visible: running
    opacity: 1 - Math.max(0, Math.min(1, (phase - 1.6) / 0.4))

    function play() {
        phase = 0
        last = Date.now()
        running = true
        prepare()
    }
    function skip() { running = false }
    function prepare() {
        if (!running || width <= 0 || height <= 0) return
        rain = AsciiRain.create(Math.ceil(width / canvas.cell), Math.ceil(height / canvas.line), Math.random)
        layers = AsciiRain.frame(rain, phase)
    }
    onWidthChanged: prepare()
    onHeightChanged: prepare()

    Timer {
        interval: 40
        repeat: true
        running: intro.running
        onTriggered: {
            const now = Date.now()
            intro.phase += Math.min(0.08, (now - intro.last) / 1000)  // Loading the avatar can stop the panel for a while.
            intro.last = now
            if (intro.phase >= 2) intro.running = false
            else if (intro.rain) intro.layers = AsciiRain.frame(intro.rain, intro.phase)
        }
    }

    Rectangle { anchors.fill: parent; color: "#06100d" }
    MouseArea {  // Nothing under it can be clicked by accident.
        anchors.fill: parent
        hoverEnabled: true
        onPressed: intro.skip()
        onWheel: wheel => { wheel.accepted = true }
    }

    Text {
        id: ruler
        visible: false
        text: "M".repeat(100)
        textFormat: Text.PlainText
        font.family: intro.colors.mono
        font.pixelSize: Math.max(13, Math.round(intro.height / 56))
        font.bold: true
        font.features: ({liga: 0, calt: 0})  // Coding fonts join «==» and «++».
    }
    component Layer: Text {
        required property var rows
        anchors.horizontalCenter: parent.horizontalCenter
        text: rows ? rows.join("\n") : ""
        textFormat: Text.PlainText
        font: ruler.font
        lineHeightMode: Text.FixedHeight
        lineHeight: canvas.line
    }
    Item {
        id: canvas
        readonly property real cell: ruler.implicitWidth / 100
        readonly property real line: cell * 2
        anchors.fill: parent
        clip: true
        Layer { rows: intro.layers?.tail; color: intro.colors.accent; opacity: 0.35 * (1 - intro.glow) }
        Layer { rows: intro.layers?.heads; color: intro.colors.text; opacity: 1 - intro.glow }
        Layer { rows: intro.layers?.solid; color: Qt.tint(intro.colors.accent, Qt.rgba(1, 1, 1, 0.45 * Math.sin(Math.PI * intro.glow))) }
    }
}
