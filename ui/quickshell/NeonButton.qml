import QtQuick
import QtQuick.Controls

// Colors come from the inherited palette: highlight is the neon accent.
Button {
    id: control
    readonly property color neon: palette.highlight
    readonly property bool lit: hovered || visualFocus || highlighted
    function tint(alpha) { return Qt.rgba(neon.r, neon.g, neon.b, alpha) }

    hoverEnabled: true
    leftPadding: 10
    rightPadding: 10
    topPadding: 6
    bottomPadding: 6
    opacity: enabled ? 1 : 0.45
    contentItem: Text {
        text: control.text
        textFormat: Text.PlainText
        font: control.font
        color: control.lit ? control.neon : control.palette.buttonText
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: NeonPanel {
        implicitWidth: 36
        implicitHeight: 30
        cut: 7
        color: control.tint(control.down ? 0.32 : control.hovered ? 0.18 : 0.07)
        borderColor: control.lit ? control.neon : control.tint(0.4)
        borderWidth: control.visualFocus ? 2 : 1
    }
}
