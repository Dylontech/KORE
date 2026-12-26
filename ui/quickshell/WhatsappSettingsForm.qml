import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: whatsappForm
    spacing: 6
    required property Theme colors
    required property var saved
    property alias notify: whatsappNotify.checked
    property alias voice: whatsappVoice.checked
    readonly property bool linked: saved.linked === true
    readonly property bool active: ["connecting", "qr", "open", "waiting"].includes(saved.state || "off")
    signal linkRequested()
    signal unlinkRequested()

    function reset() {
        notify = saved.notify !== false
        voice = saved.voice === true
    }

    Label {
        Layout.fillWidth: true
        text: whatsappForm.linked && whatsappForm.saved.name ? "WhatsApp de " + whatsappForm.saved.name : "WhatsApp"
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: whatsappForm.colors.text
    }
    Label {
        Layout.fillWidth: true
        text: whatsappForm.saved.detail || "Sin vincular."
        textFormat: Text.PlainText
        color: ["refused", "logged_out", "replaced", "storage", "missing", "no_qr"].includes(whatsappForm.saved.state)
            ? whatsappForm.colors.danger : whatsappForm.colors.accent
        wrapMode: Text.Wrap
    }
    Image {
        Layout.alignment: Qt.AlignHCenter
        Layout.preferredWidth: 260
        Layout.preferredHeight: 260
        visible: !!whatsappForm.saved.qr
        source: whatsappForm.saved.qr || ""
        cache: false
        smooth: false
        fillMode: Image.PreserveAspectFit
        Accessible.name: "Código QR para vincular WhatsApp"
    }
    CheckBox {
        id: whatsappNotify
        enabled: whatsappForm.linked
        checked: true
        text: "Avisarme de mensajes de personas"
    }
    CheckBox {
        id: whatsappVoice
        enabled: whatsappForm.linked && whatsappNotify.checked
        text: "Anunciarlos en voz alta y dejarme responder"
    }
    Label {
        Layout.fillWidth: true
        visible: whatsappVoice.checked
        color: whatsappForm.saved.voice_error ? whatsappForm.colors.danger : whatsappForm.colors.muted
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: whatsappForm.saved.voice_error || "Kore pregunta antes de leer un mensaje o reproducir un audio, y abre el micrófono solo para oír tu respuesta. Cualquiera que esté cerca puede oírlos o contestar: la voz no identifica a quien habla. Lo que dictas se envía a la API de voz."
    }
    RowLayout {
        NeonButton {
            visible: !whatsappForm.active
            text: whatsappForm.linked ? "Reconectar" : "Vincular"
            onClicked: whatsappForm.linkRequested()
        }
        NeonButton {
            visible: whatsappForm.linked || whatsappForm.active
            text: whatsappForm.linked ? "Desvincular" : "Cancelar vinculación"
            Accessible.name: "Desvincular WhatsApp y borrar sus mensajes de este equipo"
            onClicked: whatsappForm.unlinkRequested()
        }
    }
    Label {
        Layout.fillWidth: true
        color: whatsappForm.colors.danger
        wrapMode: Text.Wrap
        text: "Usa una conexión no oficial, contraria a los términos de WhatsApp: podrían bloquear tu número."
    }
    Label {
        Layout.fillWidth: true
        color: whatsappForm.colors.muted
        wrapMode: Text.Wrap
        text: "Kore pide permiso antes de cada envío y no marca los chats como leídos. Guarda en este equipo, sin cifrar, hasta 30 días de mensajes. Solo envía un chat a la API de IA cuando pides un resumen o un borrador."
    }
}
