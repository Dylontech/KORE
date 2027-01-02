import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Modes: several steps under one name. Entering and leaving go through the chat; here they are written.
NeonDialog {
    id: modesDialog
    property bool working: false
    property var items: []
    property var apps: []
    property var controls: []
    property string active: ""
    property bool loaded: false
    property string failure: ""
    property string notice: ""
    property bool editing: false
    property string replaces: ""  // The saved mode being edited.
    property var steps: []
    readonly property var kinds: [["open", "Abrir programa"], ["site", "Abrir sitio"], ["close", "Cerrar programa"], ["control", "Ajustar el sistema"]]
    readonly property string kind: kinds[kindBox.currentIndex][0]
    readonly property alias nameField: nameInput
    readonly property alias asking: confirm
    signal requested(var payload)
    signal said(string text)  // An order that goes through the chat and its permission.

    function request(payload) {
        if (working) return
        failure = notice = ""
        requested(payload)
    }
    function finish(data) {
        items = data.modes || []
        apps = data.apps || []
        controls = data.controls || []
        active = data.active || ""
        loaded = true
        notice = data.message || ""
        if (data.action === "save") editing = false
    }
    function edit(mode) {
        replaces = mode ? mode.name : ""
        nameInput.text = replaces
        // Only what a step needs: the summary is rebuilt here.
        steps = mode ? mode.steps.map(step => {
            const copy = Object.assign({}, step)
            delete copy.summary
            return copy
        }) : []
        failure = notice = ""
        editing = true
        nameInput.forceActiveFocus()
    }
    function describe(step) {
        if (step.kind === "open") return "Abrir " + (apps.find(app => app.id === step.app)?.label || step.app)
        if (step.kind === "site") return "Abrir " + (step.label || step.url) + (step.account ? " · cuenta " + step.account : "")
        if (step.kind === "close") return "Cerrar " + step.apps.join(", ")
        const control = controls.find(item => item.operation === step.operation)
        return (control ? control.label : step.operation).replace("…", step.value ?? "") + (step.name ? " · " + step.name : "")
    }
    function put(at, step) { steps = steps.map((old, i) => i === at ? step : old) }
    function drop(at) { steps = steps.filter((_, i) => i !== at) }
    function shift(at, by) {
        const to = at + by, copy = steps.slice()
        if (to < 0 || to >= copy.length) return
        copy.splice(to, 0, copy.splice(at, 1)[0])
        steps = copy
    }
    function add() {
        const place = spaceBox.value ? {workspace: spaceBox.value} : {}
        let step = null
        if (kind === "site") {
            if (siteInput.text.trim()) step = Object.assign({kind, url: siteInput.text.trim()}, place)
        } else if (kind === "control") {
            const control = controls[controlBox.currentIndex]
            if (control) step = Object.assign({kind, operation: control.operation}, control.level ? {value: levelBox.value} : {})
        } else if (apps[appBox.currentIndex]) {
            const app = apps[appBox.currentIndex]
            step = kind === "open" ? Object.assign({kind, app: app.id}, place) : {kind, apps: [app.id], every: true}
        }
        if (!step) return
        steps = steps.concat([step])
        siteInput.clear()
        stepList.positionViewAtEnd()
    }
    function save() { request({action: "save", name: nameInput.text.trim(), replaces, steps}) }
    function forget() {
        confirm.close()
        close()
        items = []
        steps = []
        editing = false
    }

    title: !editing ? "Modos" : replaces ? "Editar el modo " + replaces : "Modo nuevo"
    modal: true
    closePolicy: editing ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onOpened: {
        loaded = editing = false
        request({action: "list"})
    }

    NeonDialog {
        id: confirm
        property string name: ""
        colors: modesDialog.colors
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "Borrar"
        modal: true
        width: Math.min(340, modesDialog.width)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Borrar"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
        }
        contentItem: Label {
            text: "¿Borrar el modo «" + confirm.name + "»? Sus programas y ajustes se quedan como están."
            textFormat: Text.PlainText
            color: modesDialog.colors.text
            wrapMode: Text.Wrap
        }
        onAccepted: modesDialog.request({action: "remove", name})
    }

    contentItem: ColumnLayout {
        spacing: 8
        Label {
            objectName: "modesNote"
            Layout.fillWidth: true
            visible: text !== ""
            text: modesDialog.failure || modesDialog.notice || (!modesDialog.loaded ? "Cargando…"
                : modesDialog.editing ? "Al activarlo primero se cierran programas, después se ajusta el sistema y al final se abren y colocan las ventanas."
                : !modesDialog.items.length ? "No hay modos. Crea uno para abrir y colocar tus programas de una vez." : "")
            textFormat: Text.PlainText
            color: modesDialog.failure ? modesDialog.colors.danger : modesDialog.colors.muted
            wrapMode: Text.Wrap
        }
        ListView {
            id: list
            objectName: "modeList"
            visible: !modesDialog.editing
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 14
            model: modesDialog.items
            ScrollBar.vertical: ScrollBar {}
            delegate: ColumnLayout {
                id: row
                required property var modelData
                readonly property bool on: modelData.name === modesDialog.active
                width: list.width - 10
                spacing: 4
                Label {
                    Layout.fillWidth: true
                    text: row.modelData.name + (row.on ? " · activo" : "")
                    textFormat: Text.PlainText
                    color: row.on ? modesDialog.colors.accent : modesDialog.colors.text
                    font.bold: true
                    elide: Text.ElideRight
                }
                Label {
                    Layout.fillWidth: true
                    text: row.modelData.steps.map(step => step.summary).join("\n")
                    textFormat: Text.PlainText
                    color: modesDialog.colors.muted
                    font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                Flow {
                    Layout.fillWidth: true
                    spacing: 6
                    NeonButton {
                        text: row.on ? "Repetir" : "Activar"
                        Accessible.name: text + " el modo " + row.modelData.name
                        onClicked: {
                            modesDialog.close()
                            modesDialog.said("activa el modo " + row.modelData.name)
                        }
                    }
                    NeonButton {
                        visible: row.on
                        text: "Salir"
                        Accessible.name: "Salir del modo " + row.modelData.name
                        onClicked: {
                            modesDialog.close()
                            modesDialog.said("sal del modo " + row.modelData.name)
                        }
                    }
                    NeonButton {
                        text: "Editar"
                        Accessible.name: "Editar el modo " + row.modelData.name
                        onClicked: modesDialog.edit(row.modelData)
                    }
                    NeonButton {
                        text: "Borrar"
                        Accessible.name: "Borrar el modo " + row.modelData.name
                        onClicked: {
                            confirm.name = row.modelData.name
                            confirm.open()
                        }
                    }
                }
            }
        }
        TextField {
            id: nameInput
            visible: modesDialog.editing
            Layout.fillWidth: true
            maximumLength: 40
            placeholderText: "Nombre, por ejemplo programador"
            Accessible.name: "Nombre del modo"
        }
        ListView {
            id: stepList
            objectName: "stepList"
            visible: modesDialog.editing
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 4
            model: modesDialog.steps
            ScrollBar.vertical: ScrollBar {}
            delegate: RowLayout {
                id: stepRow
                required property int index
                required property var modelData
                width: stepList.width - 10
                spacing: 4
                Label {
                    Layout.fillWidth: true
                    text: (stepRow.index + 1) + ". " + modesDialog.describe(stepRow.modelData)
                        + (stepRow.modelData.monitor ? " · monitor " + stepRow.modelData.monitor : "")
                    textFormat: Text.PlainText
                    color: modesDialog.colors.text
                    wrapMode: Text.Wrap
                }
                SpinBox {
                    visible: ["open", "site"].includes(stepRow.modelData.kind) && !stepRow.modelData.monitor
                    Layout.preferredWidth: 110
                    to: 99
                    value: stepRow.modelData.workspace || 0
                    textFromValue: value => value ? "Esc. " + value : "Actual"
                    Accessible.name: "Escritorio del paso " + (stepRow.index + 1)
                    onValueModified: modesDialog.put(stepRow.index, Object.assign({}, stepRow.modelData, {workspace: value || null}))
                }
                NeonButton { text: "↑"; enabled: stepRow.index > 0; Accessible.name: "Subir el paso " + (stepRow.index + 1); onClicked: modesDialog.shift(stepRow.index, -1) }
                NeonButton { text: "↓"; enabled: stepRow.index < modesDialog.steps.length - 1; Accessible.name: "Bajar el paso " + (stepRow.index + 1); onClicked: modesDialog.shift(stepRow.index, 1) }
                NeonButton { text: "✕"; Accessible.name: "Quitar el paso " + (stepRow.index + 1); onClicked: modesDialog.drop(stepRow.index) }
            }
        }
        GridLayout {
            visible: modesDialog.editing
            Layout.fillWidth: true
            columns: modesDialog.width > 560 ? 4 : 2
            ComboBox {
                id: kindBox
                objectName: "stepKind"
                Layout.fillWidth: true
                model: modesDialog.kinds.map(item => item[1])
                Accessible.name: "Tipo de paso"
            }
            ComboBox {
                id: appBox
                objectName: "stepApp"
                visible: modesDialog.kind === "open" || modesDialog.kind === "close"
                Layout.fillWidth: true
                model: modesDialog.apps
                textRole: "label"
                Accessible.name: "Programa"
            }
            ComboBox {
                id: controlBox
                objectName: "stepControl"
                visible: modesDialog.kind === "control"
                Layout.fillWidth: true
                model: modesDialog.controls
                textRole: "label"
                Accessible.name: "Ajuste"
            }
            TextField {
                id: siteInput
                objectName: "stepSite"
                visible: modesDialog.kind === "site"
                Layout.fillWidth: true
                placeholderText: "YouTube o ejemplo.com"
                Accessible.name: "Sitio"
                onAccepted: modesDialog.add()
            }
            SpinBox {
                id: spaceBox
                objectName: "stepSpace"
                visible: modesDialog.kind === "open" || modesDialog.kind === "site"
                Layout.preferredWidth: 130
                to: 99
                textFromValue: value => value ? "Escritorio " + value : "Actual"
                Accessible.name: "Escritorio"
            }
            SpinBox {
                id: levelBox
                visible: modesDialog.kind === "control" && !!modesDialog.controls[controlBox.currentIndex]?.level
                Layout.preferredWidth: 130
                to: 100
                value: 50
                stepSize: 5
                editable: true
                Accessible.name: "Valor, de 0 a 100"
            }
            NeonButton {
                objectName: "stepAdd"
                text: "Añadir"
                Accessible.name: "Añadir el paso"
                enabled: modesDialog.steps.length < 24 && (modesDialog.kind !== "site" || siteInput.text.trim() !== "")
                onClicked: modesDialog.add()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            NeonButton { visible: !modesDialog.editing; text: "Modo nuevo"; enabled: modesDialog.loaded; onClicked: modesDialog.edit(null) }
            Item { Layout.fillWidth: true }
            NeonButton { visible: !modesDialog.editing; text: "Cerrar"; onClicked: modesDialog.close() }
            NeonButton { visible: modesDialog.editing; text: "Cancelar"; onClicked: { modesDialog.failure = ""; modesDialog.editing = false } }
            NeonButton {
                visible: modesDialog.editing
                text: "Guardar"
                Accessible.description: "Autoriza estos pasos cada vez que actives el modo"
                enabled: !modesDialog.working && nameInput.text.trim() !== "" && modesDialog.steps.length > 0
                onClicked: modesDialog.save()
            }
        }
    }
}
