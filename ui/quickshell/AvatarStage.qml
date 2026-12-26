import QtQuick

// Background layer for Kore's body. An avatar is any Item with the properties
// mood ("idle", "listening", "thinking", "speaking", "approval", "offline"), running and colors.
Item {
    id: stage
    required property Theme colors
    property string mood: "idle"
    property bool running: true
    property url source: fallback
    readonly property url fallback: Qt.resolvedUrl("HologramCore.qml")
    readonly property Item avatar: loader.item

    enabled: false  // Never take clicks or focus from the chat.

    function load(address) {
        loader.setSource(address, {mood: stage.mood, running: stage.running, colors: stage.colors})
    }
    onSourceChanged: load(source)
    Component.onCompleted: load(source)

    Loader {
        id: loader
        anchors.fill: parent
        asynchronous: true
        onStatusChanged: {
            if (status !== Loader.Error || source === stage.fallback) return
            console.warn("No se pudo cargar el avatar; se usa el núcleo 2D:", source)
            Qt.callLater(stage.load, stage.fallback)
        }
    }
    Binding { target: loader.item; when: !!loader.item; property: "mood"; value: stage.mood }
    Binding { target: loader.item; when: !!loader.item; property: "running"; value: stage.running }
}
