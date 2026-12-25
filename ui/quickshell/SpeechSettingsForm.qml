import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: audioForm
    spacing: 6
    required property Theme colors
    required property bool simulated
    required property var saved
    property alias modeIndex: speechModeBox.currentIndex
    property alias modelName: speechModel.text
    property alias endpoint: speechEndpoint.text
    property alias apiKey: speechKey.text
    readonly property string mode: speechModeBox.values[modeIndex]
    readonly property bool deepseek: endpoint.trim().replace(/\/+$/, "")
        === "https://api.deepseek.com/v1/tools/asr"
    readonly property bool savedKey: !!saved.api_key_set
        && modelName.trim() === saved.model && endpoint.trim() === saved.endpoint

    function reset() {
        modeIndex = Math.max(0, speechModeBox.values.indexOf(saved.mode))
        modelName = saved.model || ""
        endpoint = saved.endpoint || ""
        apiKey = ""
    }

    readonly property bool local: mode === "local"
    readonly property bool complete: !!speechEndpoint.text.trim()
        && (deepseek || !!speechModel.text.trim())
    readonly property bool valid: local
        ? complete || (!speechModel.text.trim() && !speechEndpoint.text.trim() && !speechKey.text.trim())
        : complete && (!deepseek || !!speechKey.text.trim() || savedKey)
    Label { text: "Transcripción del dictado"; color: audioForm.colors.text }
    ComboBox {
        id: speechModeBox
        Layout.fillWidth: true
        Accessible.name: "Modo de transcripción"
        readonly property var values: ["local", "hybrid", "api"]
        model: ["Local · Vosk", "Híbrido · Vosk y API", "100 % API"]
    }
    Label {
        Layout.fillWidth: true
        color: audioForm.local ? audioForm.colors.muted : audioForm.colors.accent
        wrapMode: Text.Wrap
        text: audioForm.local ? "El audio no sale del equipo. Puedes preparar el modelo sin activarlo."
            : audioForm.mode === "hybrid"
            ? "Vosk primero. Si hay poca confianza, se envía el audio a la API antes de pulsar Enviar."
            : "Cada dictado se envía a la API antes de pulsar Enviar, sin transcripción local. El botón 🎙 funciona sin Vosk."
    }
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
            : audioForm.deepseek ? "Clave de API de DeepSeek"
            : audioForm.savedKey ? "Clave guardada · deja vacío para conservar"
            : "Clave de la API de audio (opcional)"
    }
    Label {
        Layout.fillWidth: true
        color: audioForm.colors.muted
        wrapMode: Text.Wrap
        text: "API de transcripción WAV (máx. 15 s). No se comparte el historial ni se usa la clave del chat. «Oye Kore» y los permisos por voz siguen siendo locales."
    }
}
