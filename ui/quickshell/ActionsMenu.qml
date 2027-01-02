import QtQuick
import QtQuick.Controls

// Shortcuts to what Kore already understands when it is written in the chat.
Popup {
    id: menu
    required property Theme colors
    signal chosen(string text, bool send)
    signal tasksRequested()
    signal modesRequested()

    width: 230
    implicitHeight: list.contentHeight + 2 * padding
    margins: 8
    padding: 8
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
    onOpened: {
        list.currentIndex = 0
        list.positionViewAtBeginning()
    }
    background: NeonPanel {
        color: menu.colors.dialog
        borderColor: menu.colors.accent
    }

    function choose(row) {
        const action = actions.get(row)
        close()
        if (action.text) chosen(action.text, action.send)
        else if (action.label === "Modos") modesRequested()
        else tasksRequested()
    }

    // "send" is only for questions that change nothing. The rest waits in the composer.
    ListModel {
        id: actions
        ListElement { group: "Internet"; label: "Buscar en la web"; text: "/web "; send: false }
        ListElement { group: "Escritorio"; label: "Abrir un programa"; text: "abre "; send: false }
        ListElement { group: "Escritorio"; label: "Ejecutar un comando"; text: "ejecuta el comando "; send: false }
        ListElement { group: "Escritorio"; label: "Mirar mi pantalla"; text: "mira mi pantalla"; send: false }
        ListElement { group: "Escritorio"; label: "Modos"; text: ""; send: false }
        ListElement { group: "Escritorio"; label: "Ver mis rutinas"; text: "mis rutinas"; send: true }
        ListElement { group: "Organización"; label: "Crear un recordatorio"; text: "recuérdame "; send: false }
        ListElement { group: "Organización"; label: "Ver mis recordatorios"; text: "mis recordatorios"; send: true }
        ListElement { group: "Organización"; label: "Guardar un recuerdo"; text: "recuerda que "; send: false }
        ListElement { group: "Mensajes y correo"; label: "Mandar un WhatsApp"; text: "manda mensaje a "; send: false }
        ListElement { group: "Mensajes y correo"; label: "Ver correos nuevos"; text: "¿tengo correos nuevos?"; send: true }
        ListElement { group: "Archivos y código"; label: "Crear un archivo"; text: "crea el archivo "; send: false }
        ListElement { group: "Archivos y código"; label: "Tarea avanzada"; text: "/api "; send: false }
        ListElement { group: "Claude Code"; label: "Encargar una tarea"; text: "encárgale a claude que "; send: false }
        ListElement { group: "Claude Code"; label: "Ver tareas de Claude"; text: ""; send: false }
    }

    contentItem: ListView {
        id: list
        objectName: "actionList"
        focus: true
        clip: true
        model: actions
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        Keys.onReturnPressed: menu.choose(currentIndex)
        Keys.onEnterPressed: menu.choose(currentIndex)
        Keys.onSpacePressed: menu.choose(currentIndex)
        section.property: "group"
        section.delegate: Label {
            required property string section
            text: section
            color: menu.colors.muted
            font.pixelSize: 12
            topPadding: 6
            leftPadding: 6
        }
        delegate: ItemDelegate {
            id: row
            required property int index
            required property string label
            required property bool send
            width: list.width
            text: label
            topPadding: 5
            bottomPadding: 5
            highlighted: ListView.isCurrentItem
            Accessible.name: label
            Accessible.description: send ? "Se envía al elegirla" : "Prepara el mensaje sin enviarlo"
            onHoveredChanged: if (hovered) list.currentIndex = index
            onClicked: menu.choose(index)
            contentItem: Text {
                text: row.text
                color: row.highlighted ? menu.colors.accent : menu.colors.text
                font: row.font
                elide: Text.ElideRight
            }
            background: Rectangle {
                radius: 4
                color: row.highlighted ? menu.colors.surfaceRaised : "transparent"
            }
        }
    }
}
