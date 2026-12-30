import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

NeonDialog {
    id: memoryDialog
    property bool working: false
    property var items: []
    property bool share: false
    property bool loaded: false
    property string failure: ""
    property var editing: null
    property string sent: ""
    property string wanted: ""  // Project to show first.
    readonly property alias asking: confirm
    signal requested(var payload)

    readonly property var shown: {
        const plain = text => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
        const wanted = plain(search.text.trim())
        return items.filter(item => plain(item.text + " " + item.project).includes(wanted))
            .sort((a, b) => a.project.localeCompare(b.project) || b.id - a.id)
    }

    function request(payload) {
        failure = ""
        sent = payload.action
        requested(payload)
    }
    function edit(item) {
        editing = item
        memoryText.text = item ? item.text : ""
        projectName.text = item ? item.project : ""
        if (item) memoryText.forceActiveFocus()
    }
    function save() {
        const text = memoryText.text.trim(), project = projectName.text.trim()
        if (!text || working || !loaded) return
        request(editing ? {action: "edit", id: editing.id, text, project} : {action: "add", text, project})
    }
    function finish(data) {
        items = data.memories || []
        share = data.share === true
        loaded = true
        failure = ""
        if (sent === "add" || sent === "edit" || (editing && !items.some(item => item.id === editing.id))) edit(null)
        sent = ""
    }
    function ask(question, payload) {
        confirm.question = question
        confirm.payload = payload
        confirm.open()
    }
    function forget() {
        confirm.close()
        close()
        items = []
        edit(null)
    }

    title: "Memoria"
    modal: true
    closePolicy: working ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onOpened: {
        items = []
        loaded = false
        search.text = wanted
        wanted = ""
        edit(null)
        request({action: "list"})
    }

    NeonDialog {
        id: confirm
        property string question: ""
        property var payload: ({})
        colors: memoryDialog.colors
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "Olvidar"
        modal: true
        width: Math.min(340, memoryDialog.width)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Olvidar"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
        }
        contentItem: Label {
            text: confirm.question + " No se puede deshacer. Los chats guardados conservan su texto."
            textFormat: Text.PlainText
            color: memoryDialog.colors.text
            wrapMode: Text.Wrap
        }
        onAccepted: memoryDialog.request(payload)
    }

    contentItem: ColumnLayout {
        spacing: 8
        enabled: !memoryDialog.working
        TextField {
            id: memoryText
            objectName: "memoryText"
            Layout.fillWidth: true
            maximumLength: 500
            placeholderText: memoryDialog.editing ? "Texto corregido" : "Algo que Kore deba recordar"
            Accessible.name: placeholderText
            onAccepted: memoryDialog.save()
        }
        RowLayout {
            Layout.fillWidth: true
            TextField {
                id: projectName
                objectName: "memoryProject"
                Layout.fillWidth: true
                maximumLength: 60
                placeholderText: "Proyecto (opcional)"
                Accessible.name: placeholderText
                onAccepted: memoryDialog.save()
            }
            NeonButton {
                visible: memoryDialog.editing !== null
                text: "Descartar"
                onClicked: memoryDialog.edit(null)
            }
            NeonButton {
                text: memoryDialog.editing ? "Corregir" : "Recordar"
                enabled: memoryDialog.loaded && memoryText.text.trim() !== ""
                onClicked: memoryDialog.save()
            }
        }
        CheckBox {
            id: shareBox
            objectName: "memoryShare"
            Layout.fillWidth: true
            text: "Enviar a la API los relacionados"
            enabled: memoryDialog.loaded
            checked: memoryDialog.share
            palette.windowText: memoryDialog.colors.text
            onToggled: {
                memoryDialog.request({action: "share", share: checked})
                checked = Qt.binding(() => memoryDialog.share)  // Shows what was saved, not what was asked.
            }
        }
        Label {
            Layout.fillWidth: true
            text: memoryDialog.share
                ? "Tu API de chat recibe solo los recuerdos que comparten palabras con cada mensaje."
                : "Ningún recuerdo sale de este equipo."
            color: memoryDialog.colors.muted
            font.pixelSize: 12
            wrapMode: Text.Wrap
        }
        TextField {
            id: search
            objectName: "memorySearch"
            Layout.fillWidth: true
            visible: memoryDialog.items.length > 5 || text !== ""
            placeholderText: "Buscar"
            Accessible.name: "Buscar en los recuerdos"
        }
        Label {
            Layout.fillWidth: true
            visible: text !== ""
            text: memoryDialog.failure || (!memoryDialog.loaded ? "Cargando…"
                : !memoryDialog.items.length ? "Todavía no hay recuerdos. También puedes decir «recuerda que…»."
                : !memoryDialog.shown.length ? "Ningún recuerdo coincide." : "")
            textFormat: Text.PlainText
            color: memoryDialog.failure ? memoryDialog.colors.danger : memoryDialog.colors.muted
            wrapMode: Text.Wrap
        }
        ListView {
            id: list
            objectName: "memoryList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            model: memoryDialog.shown
            ScrollBar.vertical: ScrollBar {}
            delegate: ColumnLayout {
                id: row
                required property var modelData
                required property int index
                readonly property string project: modelData.project
                readonly property bool first: index === 0 || memoryDialog.shown[index - 1]?.project !== project
                width: list.width - 10
                spacing: 2
                RowLayout {
                    visible: row.first && row.project !== ""
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        text: "Proyecto " + row.project
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.bold: true
                        color: memoryDialog.colors.accent
                    }
                    NeonButton {
                        text: "Olvidar proyecto"
                        onClicked: memoryDialog.ask("¿Olvidar todos los recuerdos del proyecto «" + row.project + "»?",
                                                    {action: "delete_project", project: row.project})
                    }
                }
                Label {
                    Layout.fillWidth: true
                    text: row.modelData.text
                    textFormat: Text.PlainText
                    color: memoryDialog.colors.text
                    wrapMode: Text.Wrap
                }
                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        text: row.modelData.id + " · " + new Date(row.modelData.updated * 1000).toLocaleDateString(Qt.locale("es_MX"), "d MMM yyyy")
                            + " · " + row.modelData.source
                        textFormat: Text.PlainText
                        color: memoryDialog.colors.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    NeonButton {
                        text: "Corregir"
                        Accessible.name: "Corregir " + row.modelData.text
                        onClicked: memoryDialog.edit(row.modelData)
                    }
                    NeonButton {
                        text: "Olvidar"
                        Accessible.name: "Olvidar " + row.modelData.text
                        onClicked: memoryDialog.ask("¿Olvidar «" + row.modelData.text + "»?",
                                                    {action: "delete", id: row.modelData.id})
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            NeonButton {
                visible: memoryDialog.items.length > 0
                text: "Olvidar todo"
                onClicked: memoryDialog.ask("¿Olvidar los " + memoryDialog.items.length + " recuerdos?", {action: "delete_all"})
            }
            Item { Layout.fillWidth: true }
            NeonButton { text: "Cerrar"; onClicked: memoryDialog.close() }
        }
    }
}
