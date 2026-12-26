import QtQuick
import "KoreArt.js" as KoreArt

// Kore drawn with characters. The text never changes: animation only moves
// opacity, color and which eyes and mouth are visible.
Item {
    id: avatar
    property string mood: "idle"
    property bool running: true
    property Theme colors
    property real phase: 0  // seconds
    property real nextBlink: 2.5
    property bool mouthOpen: false
    readonly property bool eyesClosed: mood === "offline" || phase > nextBlink
    readonly property color neon: mood === "offline" ? colors.muted
        : mood === "approval" ? colors.danger : mood === "listening" ? colors.secondary : colors.accent
    readonly property real pulse: 0.5 + 0.5 * Math.sin(phase * (mood === "listening" ? 5 : 1.6))

    onMoodChanged: mouthOpen = false

    Timer {
        // Slow at rest: breathing does not need more.
        interval: avatar.mood === "idle" || avatar.mood === "offline" ? 100
            : avatar.mood === "speaking" ? 90 : 40
        repeat: true
        running: avatar.running
        onTriggered: {
            avatar.phase += interval / 1000
            if (avatar.phase > avatar.nextBlink + 0.15) avatar.nextBlink = avatar.phase + 2 + Math.random() * 4
            // An approximate rhythm; it does not follow the audio.
            if (avatar.mood === "speaking") avatar.mouthOpen = Math.random() < (avatar.mouthOpen ? 0.4 : 0.6)
        }
    }

    component Layer: Text {
        required property var rows
        text: rows ? rows.join("\n") : ""
        visible: !!rows
        textFormat: Text.PlainText
        font: ruler.font
        lineHeightMode: Text.FixedHeight
        lineHeight: canvas.cell * 2
    }
    component Part: Item {
        id: part
        required property string name
        readonly property var art: KoreArt.art[name]
        Layer { rows: part.art.base || null; color: avatar.colors.muted; opacity: 0.55 }
        Layer { rows: part.art.light || null; color: avatar.colors.text; opacity: 0.95 }
        Layer { rows: part.art.neon || null; color: avatar.neon; opacity: 0.8 + 0.2 * avatar.pulse }
        Layer {
            rows: part.art.phones || null
            color: avatar.neon
            opacity: avatar.mood === "listening" ? 0.25 + 0.75 * avatar.pulse : 0.9
        }
    }

    // Measured as drawn: FontMetrics can resolve «monospace» to another font.
    Text {
        id: ruler
        visible: false
        text: "M".repeat(KoreArt.columns)
        textFormat: Text.PlainText
        font.family: avatar.colors.mono
        font.pixelSize: 20
        font.bold: true
        font.features: ({liga: 0, calt: 0})  // Coding fonts join «==» and «++».
    }

    Item {
        id: canvas
        readonly property real cell: ruler.implicitWidth / KoreArt.columns
        width: cell * KoreArt.columns
        height: cell * 2 * KoreArt.lines
        anchors.horizontalCenter: parent.horizontalCenter
        // Feet of the drawing on the lower edge, like someone behind the chat.
        y: parent.height - height * scale
        transformOrigin: Item.Top
        scale: Math.min(avatar.width / width, avatar.height * 0.82 / height)
        opacity: avatar.mood === "offline" ? 0.4 : 0.88 + 0.12 * avatar.pulse

        Part { name: "body" }
        Part { name: "eyesOpen"; visible: !avatar.eyesClosed }
        Part { name: "eyesClosed"; visible: avatar.eyesClosed }
        Part { name: "mouthClosed"; visible: !avatar.mouthOpen }
        Part { name: "mouthOpen"; visible: avatar.mouthOpen }

        // A band of light goes down the drawing while Kore thinks.
        Item {
            id: scan
            visible: avatar.mood === "thinking"
            width: parent.width
            height: canvas.cell * 8
            y: (avatar.phase * 0.45 % 1) * (canvas.height + height) - height
            clip: true
            Layer { y: -scan.y; rows: KoreArt.art.body.base; color: avatar.neon }
            Layer { y: -scan.y; rows: KoreArt.art.body.light; color: avatar.neon }
        }
    }
}
