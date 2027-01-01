import QtQuick

// Background layer for Kore's body. An avatar is any Item with the properties
// mood ("idle", "listening", "thinking", "speaking", "approval", "offline", and at login "asleep"
// and "greeting"), running, colors and mouth ({vowel: "a", "e", "i", "o", "u" or "", level: 0 to 1}).
Item {
    id: stage
    required property Theme colors
    property string mood: "idle"
    property string emotion: "neutral"  // "happy", "surprised", "sad", "doubtful". Only for avatars that declare it.
    property bool running: true
    property bool clear: false  // Nothing is drawn over the avatar. Only for avatars that declare it.
    property var mouth: ({vowel: "", level: 0})
    property url source: fallbacks[0]
    // Tried in order when an avatar does not load, for example without Qt Quick 3D.
    readonly property var fallbacks: [Qt.resolvedUrl("AsciiAvatar.qml"), Qt.resolvedUrl("HologramCore.qml")]
    readonly property Item avatar: loader.item
    readonly property bool replaced: loader.source.toString() !== source.toString()  // By a fallback.

    property var room: null  // Kore's room, only for avatars that can show it.
    property string spot: "room"
    signal used(string spot)
    property string outfit: ""  // Only for avatars with clothes.
    readonly property var outfits: loader.item?.outfits ?? []
    readonly property string worn: loader.item?.worn?.id ?? ""

    enabled: !!room  // Otherwise it never takes clicks from the chat.

    function load(address) {
        loader.setSource(address, {mood: stage.mood, running: stage.running, mouth: stage.mouth, colors: stage.colors})
    }
    onSourceChanged: load(source)
    Component.onCompleted: load(source)

    Loader {
        id: loader
        anchors.fill: parent
        asynchronous: true
        onStatusChanged: {
            if (status !== Loader.Error) return
            const next = stage.fallbacks[stage.fallbacks.findIndex(item => item.toString() === source.toString()) + 1]
            if (!next) return
            console.warn("No se pudo cargar el avatar", source, "y se usa", next)
            Qt.callLater(stage.load, next)
        }
    }
    Binding { target: loader.item; when: !!loader.item; property: "mood"; value: stage.mood }
    Binding { target: loader.item; when: !!loader.item; property: "running"; value: stage.running }
    Binding { target: loader.item; when: !!loader.item; property: "mouth"; value: stage.mouth }
    Binding { target: loader.item; when: loader.item?.emotion !== undefined; property: "emotion"; value: stage.emotion }
    Binding { target: loader.item; when: loader.item?.clear !== undefined; property: "clear"; value: stage.clear }
    Binding { target: loader.item; when: loader.item?.room !== undefined; property: "room"; value: stage.room }
    Binding { target: loader.item; when: loader.item?.spot !== undefined; property: "spot"; value: stage.spot }
    Binding { target: loader.item; when: loader.item?.outfit !== undefined; property: "outfit"; value: stage.outfit }
    Connections {
        target: loader.item
        ignoreUnknownSignals: true
        function onUsed(spot) { stage.used(spot) }
    }
}
