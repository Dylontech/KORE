import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A concrete question inside a Kore message. Only listed options can be sent.
NeonPanel {
    id: card
    required property var question
    required property Theme colors
    signal chosen(var option)
    signal cancelled()
    readonly property var suggestions: question.options.slice(0, question.suggested)
    readonly property var matches: {
        const text = plain(search.text)
        if (!text) return []
        return question.options.filter(option => plain(option.label + " " + option.id).includes(text)).slice(0, 5)
    }
    function plain(text) { return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim() }

    color: colors.background
    cut: 8
    borderColor: colors.border
    implicitHeight: content.implicitHeight + 20
    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        Label {
            Layout.fillWidth: true
            visible: card.suggestions.length > 0
            text: "¿Es una de estas?"
            color: card.colors.muted
        }
        Repeater {
            model: card.suggestions
            delegate: NeonButton {
                required property var modelData
                Layout.fillWidth: true
                text: modelData.label
                Accessible.name: "Elegir " + modelData.label
                onClicked: card.chosen(modelData)
            }
        }
        TextField {
            id: search
            objectName: "questionSearch"
            Layout.fillWidth: true
            placeholderText: card.suggestions.length ? "Buscar otra aplicación…" : "Buscar aplicación…"
            Accessible.name: "Buscar entre las aplicaciones instaladas"
            onAccepted: if (card.matches.length) card.chosen(card.matches[0])
        }
        Repeater {
            model: card.matches
            delegate: NeonButton {
                required property var modelData
                Layout.fillWidth: true
                text: modelData.label
                Accessible.name: "Elegir " + modelData.label
                onClicked: card.chosen(modelData)
            }
        }
        Label {
            Layout.fillWidth: true
            visible: search.text.trim() !== "" && !card.matches.length
            text: "No hay ninguna aplicación instalada con ese nombre."
            color: card.colors.muted
            wrapMode: Text.Wrap
        }
        NeonButton {
            Layout.alignment: Qt.AlignRight
            text: "Ninguna"
            Accessible.name: "Cancelar la pregunta"
            onClicked: card.cancelled()
        }
    }
}
