import QtQuick
import QtQuick.Controls
import Quickshell

NeonButton {
    required property string value
    property string caption: "Copiar"
    text: feedback.running ? "✓ Copiado" : caption
    enabled: value.length > 0
    onClicked: {
        Quickshell.clipboardText = value
        feedback.restart()
    }
    Timer { id: feedback; interval: 1600 }
}
