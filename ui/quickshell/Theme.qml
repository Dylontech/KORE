import QtQuick

QtObject {
    // Translucent layers: window < surfaces < insets < dialogs.
    readonly property color window: "#d606100d"
    readonly property color surface: "#b80b1a16"
    readonly property color surfaceRaised: "#b8151530"
    readonly property color background: "#d9030a08"
    readonly property color dialog: "#f7081512"
    readonly property color border: "#552bffae"
    readonly property color text: "#e9f7f1"
    readonly property color muted: "#9fbcb1"
    readonly property color accent: "#2bffae"
    readonly property color secondary: "#9b6bff"
    readonly property color secondaryText: "#b999ff"  // Violet light enough for small labels.
    readonly property color danger: "#ff6b7a"
    readonly property string mono: "monospace"
    readonly property int radius: 10
}
