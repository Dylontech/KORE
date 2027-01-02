import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// The programs Kore may look at without asking. Taking one out applies at once.
ColumnLayout {
    id: screenForm
    spacing: 6
    required property Theme colors
    property var programs: []
    property string failure: ""
    signal revoked(string program)

    Label { text: "Programas que Kore puede mirar sin preguntar"; color: screenForm.colors.text }
    Repeater {
        model: screenForm.programs
        RowLayout {
            required property var modelData
            Layout.fillWidth: true
            Label {
                Layout.fillWidth: true
                text: modelData.label
                textFormat: Text.PlainText
                color: screenForm.colors.text
                elide: Text.ElideRight
            }
            NeonButton {
                objectName: "revoke-" + modelData.id
                text: "Quitar"
                Accessible.name: "Quitar " + modelData.label
                onClicked: screenForm.revoked(modelData.id)
            }
        }
    }
    Label {
        Layout.fillWidth: true
        text: screenForm.failure || (screenForm.programs.length ? "" : "Ninguno. ")
            + "Kore solo mira cuando se lo pides, con «mira mi pantalla» o «mira esta ventana», y envía la imagen a tu API de chat. "
            + "El permiso vale para todo lo que muestre el programa, también pestañas privadas."
        textFormat: Text.PlainText
        color: screenForm.failure ? screenForm.colors.danger : screenForm.colors.muted
        wrapMode: Text.Wrap
    }
}
