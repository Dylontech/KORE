import QtQuick
import QtQuick.Controls

Dialog {
    id: dialog
    required property Theme colors
    padding: 14
    background: NeonPanel {
        cut: 16
        color: dialog.colors.dialog
        borderColor: dialog.colors.accent
    }
    header: Label {
        text: dialog.title
        textFormat: Text.PlainText
        color: dialog.colors.accent
        font.family: dialog.colors.mono
        font.bold: true
        elide: Text.ElideRight
        leftPadding: 14
        rightPadding: 24
        topPadding: 14
    }
    footer: DialogButtonBox {
        visible: count > 0
        padding: 14
        topPadding: 0
        spacing: 8
        alignment: Qt.AlignRight
        background: null
        delegate: NeonButton {}
    }
    Overlay.modal: Rectangle { color: "#99020605" }
}
