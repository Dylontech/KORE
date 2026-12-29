import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: personalityForm
    spacing: 6
    required property Theme colors
    required property var saved
    // Each option: its value, its name and, for a character, what to expect from it.
    readonly property var traits: [
        {key: "character", title: "Personaje", options: [
            ["kore", "Kore, sin personaje", "Su forma de ser de siempre."],
            ["tsundere", "Tsundere", "Te ayuda, pero no es que le importes ni nada."],
            ["kuudere", "Kuudere", "Fría y serena. El cariño se le nota en los detalles."],
            ["genki", "Genki", "Pura energía: celebra hasta el commit más pequeño."],
            ["dandere", "Dandere", "Tímida y dulce, hasta que el tema le gusta."],
            ["chuunibyou", "Chuunibyou", "Porta un poder oculto. Tus errores son batallas épicas."],
            ["ojou_sama", "Ojou-sama", "Señorita refinada que te concede su ayuda. ¡Ohohoho!"],
            ["senpai", "Senpai", "Con más experiencia, paciente, y cree en ti."],
            ["yandere", "Yandere", "Devoción de comedia. No le gusta esa otra pestaña."],
            ["butler", "Mayordomo", "Cortesía impecable e ironía muy fina."],
            ["ship_ai", "IA de nave", "Calma absoluta desde el puente de mando."],
            ["noir", "Detective noir", "Llovía. Otro bug, otro caso."],
            ["sage", "Maestra sabia", "Proverbios y calma, pero también la respuesta."],
            ["villain", "Villana teatral", "Su plan maestro es ayudarte. ¡Mua-ja-ja!"],
            ["pirate", "Pirata", "¡Arr! A toda vela hacia la solución."],
            ["bard", "Bardo", "Canta tus hazañas, con alguna rima."],
            ["gremlin", "Gremlin de internet", "Memes y caos de las 3 a. m., con datos correctos."],
            ["hacker", "Hacker cyberpunk", "Neón, terminal y cero fe en las megacorporaciones."]
        ]},
        {key: "intensity", title: "Intensidad del personaje", options: [["normal", "Normal"], ["subtle", "Sutil"], ["intense", "Intensa"]]},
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
            readonly property string hint: (modelData.options.find(
                option => option[0] === personalityForm.values[modelData.key]) || [])[2] || ""
            visible: modelData.key !== "intensity" || (personalityForm.values.character || "kore") !== "kore"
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
            Label {
                objectName: trait.modelData.key + "Hint"
                Layout.fillWidth: true
                visible: text !== ""
                text: trait.hint
                color: personalityForm.colors.muted
                wrapMode: Text.Wrap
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
            ? "Cambia cómo habla Kore, no lo que puede hacer. El nombre se envía solo a tu API de chat, con cada mensaje. El tono, las respuestas y el humor mandan sobre el personaje. También puedes decir «sé tsundere», «sé más breve» o «llámame Ana»."
            : "El nombre solo admite letras, espacios, puntos, guiones y apóstrofos."
    }
}
