import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// What the chat API may look up by itself, and whether it may chain actions. Shown in the permissions tab.
ColumnLayout {
    id: toolForm
    spacing: 6
    required property Theme colors
    property var values: ({})
    readonly property var sources: [
        ["reminders", "Recordatorios y alarmas"], ["memories", "Recuerdos"],
        ["routines", "Rutinas"], ["windows", "Ventanas abiertas y sus títulos"],
        ["mail", "Correo, con su texto"], ["whatsapp", "Mensajes de WhatsApp"], ["web", "Internet, sin que lo pidas"]
    ]

    function fill(saved) {
        const next = {actions: saved?.actions === true}
        for (const [key] of sources) next[key] = saved?.[key] === true
        values = next
    }

    Label { text: "Kore puede consultar al responder"; color: toolForm.colors.text }
    Repeater {
        model: toolForm.sources
        CheckBox {
            required property var modelData
            objectName: "tool-" + modelData[0]
            text: modelData[1]
            checked: toolForm.values[modelData[0]] === true
            onToggled: {
                toolForm.values = Object.assign({}, toolForm.values, {[modelData[0]]: checked})
                checked = Qt.binding(() => toolForm.values[modelData[0]] === true)
            }
        }
    }
    Label {
        Layout.fillWidth: true
        text: "Lo que marques puede enviarse a tu API de chat cuando lo necesite para responder. Las ventanas, el correo "
            + "y WhatsApp incluyen datos privados, tuyos y de otras personas. Solo consulta: no cambia nada. Buscar en internet "
            + "usa la API avanzada, si tienes una, y puede tener costo. Los recuerdos requieren además "
            + "«Enviar a la API los relacionados», en Memoria."
        textFormat: Text.PlainText
        color: toolForm.colors.muted
        wrapMode: Text.Wrap
    }
    CheckBox {
        objectName: "tool-actions"
        text: "Hacer tareas de varios pasos"
        checked: toolForm.values.actions === true
        onToggled: {
            toolForm.values = Object.assign({}, toolForm.values, {actions: checked})
            checked = Qt.binding(() => toolForm.values.actions === true)
        }
    }
    Label {
        Layout.fillWidth: true
        text: "Kore podrá encadenar programas, ventanas, rutinas, recordatorios, archivos y comandos en una petición. Cada paso sigue el "
            + "permiso de arriba. Con WhatsApp marcado también prepara mensajes, y siempre pregunta antes de enviarlos. El resultado de cada paso y la salida de los comandos se envían a la API que hace la tarea."
        textFormat: Text.PlainText
        color: toolForm.colors.muted
        wrapMode: Text.Wrap
    }
}
