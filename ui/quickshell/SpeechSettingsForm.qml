import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: audioForm
    spacing: 6
    required property Theme colors
    required property bool simulated
    required property var saved
    property alias modelName: speechModel.text
    property alias endpoint: speechEndpoint.text
    property alias apiKey: speechKey.text
    readonly property bool deepseek: endpoint.trim().replace(/\/+$/, "")
        === "https://api.deepseek.com/v1/tools/asr"
    readonly property bool savedKey: !!saved.api_key_set
        && modelName.trim() === saved.model && endpoint.trim() === saved.endpoint

    readonly property var output: ({
        enabled: speakBox.checked, volume: volumeSlider.value / 100, read_private: privateBox.checked
    })

    function reset() {
        speakBox.checked = saved.output?.enabled === true
        volumeSlider.value = Math.round((saved.output?.volume ?? 0.8) * 100)
        privateBox.checked = saved.output?.read_private === true
        modelName = saved.model || ""
        endpoint = saved.endpoint || ""
        apiKey = ""
    }

    readonly property bool complete: !!speechEndpoint.text.trim()
        && (deepseek || !!speechModel.text.trim())
    readonly property bool empty: !speechModel.text.trim() && !speechEndpoint.text.trim() && !speechKey.text.trim()
    readonly property bool valid: empty || (complete && (!deepseek || !!speechKey.text.trim() || savedKey))
    CheckBox { id: speakBox; text: "Kore responde en voz alta" }
    RowLayout {
        visible: speakBox.checked
        Layout.fillWidth: true
        Label { text: "Volumen"; color: audioForm.colors.text }
        Slider {
            id: volumeSlider
            Layout.fillWidth: true
            Accessible.name: "Volumen de la voz"
            from: 0
            to: 100
            stepSize: 5
            value: 80
        }
        Label { text: Math.round(volumeSlider.value) + " %"; color: audioForm.colors.text }
    }
    CheckBox {
        id: privateBox
        visible: speakBox.checked
        Layout.fillWidth: true
        text: "Leer también correos, recordatorios y comandos"
    }
    Label {
        Layout.fillWidth: true
        color: audioForm.colors.muted
        wrapMode: Text.Wrap
        text: "Solo contesta en voz alta a lo que le dictas. La voz se genera en este equipo con Piper. Mientras habla, el micrófono queda en pausa."
    }
    Label { text: "Transcripción del dictado"; color: audioForm.colors.text }
    Label { visible: !audioForm.deepseek; text: "Modelo de audio"; color: audioForm.colors.text }
    TextField {
        id: speechModel
        visible: !audioForm.deepseek
        Layout.fillWidth: true
        Accessible.name: "Modelo de audio"
        placeholderText: "ID del modelo de transcripción"
        onTextChanged: if (speechKey) speechKey.clear()
    }
    Label {
        visible: audioForm.deepseek
        Layout.fillWidth: true
        color: audioForm.colors.muted
        wrapMode: Text.Wrap
        text: "DeepSeek ASR detecta el idioma automáticamente; no requiere nombre de modelo."
    }
    Label { text: "URL completa de transcripción"; color: audioForm.colors.text }
    TextField {
        id: speechEndpoint
        Layout.fillWidth: true
        Accessible.name: "URL de la API de audio"
        placeholderText: "https://api.deepseek.com/v1/tools/asr o …/v1/audio/transcriptions"
        onTextChanged: if (speechKey) speechKey.clear()
    }
    TextField {
        id: speechKey
        Layout.fillWidth: true
        Accessible.name: "Clave de la API de audio"
        echoMode: TextInput.Password
        enabled: !audioForm.simulated && audioForm.complete
        placeholderText: audioForm.simulated ? "Sin credenciales en Simulación"
            : audioForm.savedKey ? "Clave guardada · deja vacío para conservar"
            : audioForm.deepseek ? "Clave de API de DeepSeek"
            : "Clave de la API de audio (opcional)"
    }
    Label {
        Layout.fillWidth: true
        color: audioForm.colors.muted
        wrapMode: Text.Wrap
        text: "Cada dictado (máx. 15 s) se envía a esta API, sin el historial. No se usa la clave del chat. Deja los campos vacíos para desactivar el dictado. «Oye Kore» y los permisos por voz se reconocen en este equipo."
    }
}
