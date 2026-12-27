import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: personalityForm
    spacing: 6
    required property Theme colors
    required property var saved
    readonly property var traits: [
        {key: "tone", title: "Tono", options: [["friendly", "Amigable"], ["direct", "Directo"], ["formal", "Formal, de usted"]]},
        {key: "length", title: "Respuestas", options: [["normal", "Normales"], ["short", "Breves"], ["long", "Detalladas"]]},
        {key: "humor", title: "Humor", options: [["normal", "Normal"], ["none", "Sin bromas"], ["playful", "Bromista"]]}
    ]
    property var values: ({})
    // QML has no \p{L}: a letter is what has two cases.
    readonly property bool valid: Array.from(nameField.text.trim()).every(
        char => " .'-".includes(char) || char.toLowerCase() !== char.toUpperCase())
    readonly property var result: Object.assign({}, values, {name: nameField.text.trim()})

    function fill(from) {
        const next = {}
        for (const trait of traits) next[trait.key] = from[trait.key] || trait.options[0][0]
        values = next
        nameField.text = from.name || ""
    }
    function reset() { fill(saved) }
    function change(key, value) { values = Object.assign({}, values, {[key]: value}) }

    Repeater {
        model: personalityForm.traits
        ColumnLayout {
            id: trait
            required property var modelData
            Layout.fillWidth: true
            Label { text: trait.modelData.title; color: personalityForm.colors.text }
            ComboBox {
                objectName: trait.modelData.key
                Layout.fillWidth: true
                Accessible.name: trait.modelData.title
                model: trait.modelData.options.map(option => option[1])
                currentIndex: trait.modelData.options.findIndex(
                    option => option[0] === personalityForm.values[trait.modelData.key])
                onActivated: index => {
                    personalityForm.change(trait.modelData.key, trait.modelData.options[index][0])
                    // Choosing by hand drops the binding, and «Restablecer» needs it.
                    currentIndex = Qt.binding(() => trait.modelData.options.findIndex(
                        option => option[0] === personalityForm.values[trait.modelData.key]))
                }
            }
        }
    }
    Label { text: "Cómo te llama"; color: personalityForm.colors.text }
    TextField {
        id: nameField
        objectName: "userName"
        Layout.fillWidth: true
        maximumLength: 40
        placeholderText: "Sin nombre"
        Accessible.name: "Cómo quieres que te llame Kore"
    }
    NeonButton {
        text: "Restablecer"
        Accessible.name: "Volver a la personalidad inicial, sin guardar todavía"
        onClicked: personalityForm.fill({})
    }
    Label {
        Layout.fillWidth: true
        color: personalityForm.valid ? personalityForm.colors.muted : personalityForm.colors.danger
        wrapMode: Text.Wrap
        text: personalityForm.valid
            ? "Cambia cómo habla Kore, no lo que puede hacer. El nombre se envía solo a tu API de chat, con cada mensaje. También puedes decir «sé más breve», «háblame de usted» o «llámame Ana»."
            : "El nombre solo admite letras, espacios, puntos, guiones y apóstrofos."
    }
}
