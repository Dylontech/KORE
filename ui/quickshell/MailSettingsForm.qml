import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: mailForm
    spacing: 6
    required property Theme colors
    required property bool simulated
    required property var saved
    property alias address: mailAddress.text
    property alias password: mailPassword.text
    property alias notify: mailNotify.checked
    readonly property bool connected: !!saved.address
    readonly property bool savedPassword: connected && address.trim().toLowerCase() === saved.address
    readonly property bool valid: /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(address.trim())
        && (simulated || savedPassword || !!password.trim())
    signal disconnectRequested()

    function reset() {
        address = saved.address || ""
        password = ""
        notify = connected ? saved.notify === true : true
    }

    Label { text: "Gmail"; color: mailForm.colors.text }
    TextField {
        id: mailAddress
        Layout.fillWidth: true
        Accessible.name: "Dirección de Gmail"
        placeholderText: "nombre@gmail.com"
        onTextChanged: if (mailPassword) mailPassword.clear()
    }
    TextField {
        id: mailPassword
        Layout.fillWidth: true
        Accessible.name: "Contraseña de aplicación de Google"
        echoMode: TextInput.Password
        enabled: !mailForm.simulated
        placeholderText: mailForm.simulated ? "Sin credenciales en Simulación"
            : mailForm.savedPassword ? "Contraseña guardada · deja vacío para conservar"
            : "Contraseña de aplicación (16 letras)"
    }
    CheckBox { id: mailNotify; checked: true; text: "Avisarme de correos nuevos" }
    NeonButton {
        visible: mailForm.connected
        text: "Desconectar"
        Accessible.name: "Desconectar el correo y borrar su contraseña"
        onClicked: mailForm.disconnectRequested()
    }
    Label {
        Layout.fillWidth: true
        visible: mailForm.saved.rejected === true
        color: mailForm.colors.danger
        wrapMode: Text.Wrap
        text: "Gmail rechazó la contraseña guardada. Crea otra y escríbela aquí."
    }
    Label {
        Layout.fillWidth: true
        color: mailForm.colors.muted
        wrapMode: Text.Wrap
        text: "Usa una contraseña de aplicación, no la de tu cuenta: créala en myaccount.google.com/apppasswords (requiere verificación en dos pasos). Se guarda en el llavero del sistema. Kore solo lee: no envía, borra ni marca correos. Los avisos se hacen en este equipo; el texto va a la API de IA cuando pides resumir o analizar, y si activaste los vencimientos dudosos en Iniciativa."
    }
}
