import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: initiativeForm
    spacing: 4
    required property Theme colors
    required property var saved
    readonly property var options: [
        ["games", "Preguntar a qué jugar al abrir Steam"],
        ["projects", "Preguntar en qué proyecto al abrir VS Code"],
        ["git", "Avisar de trabajo sin guardar en git"],
        ["deadlines", "Avisar de vencimientos en mis correos"],
        ["breaks", "Sugerir una pausa cada 2 horas"],
        ["digest", "Resumen al empezar el día"],
        ["voice", "Leer las sugerencias en voz alta"]
    ]
    property var values: ({})

    function reset() {
        const next = {enabled: saved.enabled === true, deadlines_api: saved.deadlines_api !== false}
        for (const [key] of options) next[key] = saved[key] !== false
        values = next
    }
    function change(key, value) { values = Object.assign({}, values, {[key]: value}) }

    CheckBox {
        text: "Dejar que Kore tome la iniciativa"
        checked: initiativeForm.values.enabled === true
        onToggled: initiativeForm.change("enabled", checked)
    }
    Repeater {
        model: initiativeForm.options
        CheckBox {
            required property var modelData
            Layout.leftMargin: 16
            enabled: initiativeForm.values.enabled === true
            text: modelData[1]
            checked: initiativeForm.values[modelData[0]] === true
            onToggled: initiativeForm.change(modelData[0], checked)
        }
    }
    CheckBox {
        Layout.leftMargin: 16
        enabled: initiativeForm.values.enabled === true && initiativeForm.values.deadlines === true
        text: "Consultar a la API los correos dudosos"
        checked: initiativeForm.values.deadlines_api === true
        onToggled: initiativeForm.change("deadlines_api", checked)
    }
    Label {
        Layout.fillWidth: true
        color: initiativeForm.colors.muted
        wrapMode: Text.Wrap
        text: "Kore mira en este equipo qué ventanas abres, tus juegos de Steam, tus proyectos de VS Code y tu correo. Solo si un correo parece un vencimiento y su fecha no está clara, envía ese correo a tu API de chat (máximo 5 al día). Nada se abre sin que pulses un botón. La voz usa los ajustes de Voz y audio."
    }
}
