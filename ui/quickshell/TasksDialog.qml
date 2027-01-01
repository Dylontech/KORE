import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Tasks for Claude Code: their state, what they changed, and the decision about it.
NeonDialog {
    id: tasksDialog
    property bool working: false
    property var items: []
    property bool loaded: false
    property string failure: ""
    property string notice: ""
    property int selected: 0
    property var review: null
    property var waiting: null  // A click while the list was being refreshed.
    readonly property var task: items.find(item => item.id === selected) || null
    readonly property var lines: review ? review.diff.split("\n") : []
    readonly property alias asking: confirm
    readonly property alias testing: trial
    readonly property bool trying: task?.trial?.state === "running"
    signal requested(var payload)
    signal said(string text)  // An order that goes through the chat and its permission.

    function request(payload) {
        if (working) {
            if (payload.action !== "list") waiting = payload
            return
        }
        if (payload.action !== "list") failure = notice = ""
        requested(payload)
    }
    onWorkingChanged: {
        if (working || !waiting) return
        const payload = waiting
        waiting = null
        if (visible) Qt.callLater(request, payload)
    }
    function show(item) {
        selected = item.id
        review = null
        request({action: "review", id: item.id})
    }
    function back() {
        selected = 0
        review = null
        failure = ""
    }
    function finish(data) {
        // The same list again must not move the scroll.
        if (JSON.stringify(items) !== JSON.stringify(data.tasks || [])) items = data.tasks || []
        loaded = true
        if (data.message) notice = data.message
        if (data.review && data.id === selected) review = data.review
        if (data.action === "accept" || data.action === "remove" || (selected && !task)) back()
    }
    function forget() {
        confirm.close()
        trial.close()
        close()
        items = []
        waiting = null
        back()
    }

    title: task ? "Tarea " + task.id + " · " + task.project : "Tareas para Claude Code"
    modal: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
    onOpened: {
        loaded = false
        notice = ""
        back()
        request({action: "list"})
    }

    Timer {
        interval: 3000
        repeat: true
        running: tasksDialog.visible && !tasksDialog.working && !confirm.visible && !trial.visible
            && tasksDialog.items.some(item => item.state === "running" || item.trial?.state === "running")
        onTriggered: tasksDialog.request({action: "list"})
    }

    NeonDialog {
        id: confirm
        property int number: 0
        property bool written: false
        function ask(item) {
            number = item.id
            written = item.started
            open()
        }
        colors: tasksDialog.colors
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "Descartar"
        modal: true
        width: Math.min(340, tasksDialog.width)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Descartar"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
        }
        contentItem: Label {
            text: "¿Descartar la tarea " + confirm.number + "?"
                + (confirm.written ? " Se borra también lo que quede en su copia, sin papelera. Tu proyecto no cambia." : "")
            textFormat: Text.PlainText
            color: tasksDialog.colors.text
            wrapMode: Text.Wrap
        }
        onAccepted: tasksDialog.request({action: "remove", id: number})
    }

    NeonDialog {
        id: trial
        property int number: 0
        function ask(item) {
            number = item.id
            command.text = item.trial?.command || item.command
            open()
        }
        colors: tasksDialog.colors
        parent: Overlay.overlay
        anchors.centerIn: parent
        title: "Probar la tarea " + number
        modal: true
        width: Math.min(460, tasksDialog.width)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Ejecutar"
            standardButton(Dialog.Ok).enabled = Qt.binding(() => command.text.trim() !== "")
            standardButton(Dialog.Cancel).text = "Cancelar"
            command.forceActiveFocus()
        }
        contentItem: ColumnLayout {
            spacing: 8
            TextField {
                id: command
                objectName: "trialCommand"
                Layout.fillWidth: true
                maximumLength: 4000
                font.family: tasksDialog.colors.mono
                placeholderText: "Comando, por ejemplo pytest -q"
                Accessible.name: "Comando de las pruebas"
                onAccepted: if (text.trim()) trial.accept()
            }
            Label {
                Layout.fillWidth: true
                text: "Ejecuta el código que escribió Claude, en una copia desechable. No tiene internet ni puede cambiar tus archivos, pero puede leerlos.\n\n"
                    + "La copia no incluye lo que git ignora, como .venv o node_modules. Usa $PROYECTO para llegar a tu carpeta original."
                textFormat: Text.PlainText
                color: tasksDialog.colors.muted
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
        }
        onAccepted: tasksDialog.request({action: "test", id: number, command: command.text.trim()})
    }

    contentItem: ColumnLayout {
        spacing: 8
        Label {
            objectName: "tasksNote"
            Layout.fillWidth: true
            visible: text !== ""
            text: tasksDialog.failure || tasksDialog.notice || (!tasksDialog.loaded ? "Cargando…"
                : !tasksDialog.items.length ? "No hay tareas. Di «encárgale a Claude que corrija las pruebas en MiProyecto»." : "")
            textFormat: Text.PlainText
            color: tasksDialog.failure ? tasksDialog.colors.danger : tasksDialog.colors.muted
            wrapMode: Text.Wrap
        }
        ListView {
            id: list
            objectName: "taskList"
            visible: !tasksDialog.task
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 12
            model: tasksDialog.items
            ScrollBar.vertical: ScrollBar {}
            delegate: ColumnLayout {
                id: row
                required property var modelData
                width: list.width - 10
                spacing: 2
                Label {
                    Layout.fillWidth: true
                    text: row.modelData.id + ". " + row.modelData.goal
                    textFormat: Text.PlainText
                    color: tasksDialog.colors.text
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    wrapMode: Text.Wrap
                }
                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        text: row.modelData.label + " · " + row.modelData.project
                        textFormat: Text.PlainText
                        color: row.modelData.state === "failed" ? tasksDialog.colors.danger
                            : row.modelData.state === "done" ? tasksDialog.colors.accent : tasksDialog.colors.muted
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                    NeonButton {
                        visible: row.modelData.state === "proposed"
                        text: "Empezar"
                        Accessible.name: "Revisar y empezar la tarea " + row.modelData.id
                        onClicked: {
                            tasksDialog.close()
                            tasksDialog.said("empieza la tarea " + row.modelData.id + " de Claude")
                        }
                    }
                    NeonButton {
                        visible: row.modelData.state === "running"
                        text: "Detener"
                        Accessible.name: "Detener la tarea " + row.modelData.id
                        onClicked: tasksDialog.request({action: "stop", id: row.modelData.id})
                    }
                    NeonButton {
                        visible: row.modelData.started
                        text: "Ver"
                        Accessible.name: "Ver la tarea " + row.modelData.id
                        onClicked: tasksDialog.show(row.modelData)
                    }
                    NeonButton {
                        visible: !row.modelData.started
                        text: "Descartar"
                        Accessible.name: "Descartar la tarea " + row.modelData.id
                        onClicked: confirm.ask(row.modelData)
                    }
                }
            }
        }
        ListView {
            id: diff
            objectName: "taskDiff"
            visible: tasksDialog.task !== null
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: tasksDialog.lines
            ScrollBar.vertical: ScrollBar {}
            header: Label {
                width: diff.width - 10
                bottomPadding: 10
                textFormat: Text.PlainText
                color: tasksDialog.colors.text
                wrapMode: Text.Wrap
                text: {
                    const task = tasksDialog.task, review = tasksDialog.review
                    if (!task) return ""
                    const parts = [task.label + "\n" + task.goal]
                    if (task.report) parts.push(task.report)
                    if (!review) parts.push("Leyendo los cambios…")
                    else if (task.state === "accepted") parts.push("Los cambios ya están en tu proyecto, sin commit.")
                    else if (!review.files.length) parts.push("No hay archivos nuevos ni cambiados.")
                    else parts.push("Archivos:\n" + review.files.map(file => "- " + file.path + " (" + file.change + ")").join("\n"))
                    if (review?.ignored.length) parts.push("Git ignora estos y no se copiarían:\n- " + review.ignored.join("\n- "))
                    if (task.trial && task.state !== "accepted") {
                        const old = review && review.digest !== task.trial.digest ? " Los archivos cambiaron después." : ""
                        parts.push("Pruebas: " + (task.trial.summary || "en marcha…") + old + "\n$ " + task.trial.command
                                   + (task.trial.output ? "\n\n" + task.trial.output : ""))
                    }
                    return parts.join("\n\n")
                }
            }
            delegate: Text {
                required property string modelData
                width: diff.width - 10
                text: modelData
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
                font.family: tasksDialog.colors.mono
                font.pixelSize: 12
                color: /^(diff |index |\+\+\+ |--- |@@)/.test(modelData) ? tasksDialog.colors.secondaryText
                    : modelData.startsWith("+") ? tasksDialog.colors.accent
                    : modelData.startsWith("-") ? tasksDialog.colors.danger : tasksDialog.colors.muted
            }
        }
        RowLayout {
            Layout.fillWidth: true
            NeonButton { visible: tasksDialog.task !== null; text: "Volver"; onClicked: tasksDialog.back() }
            Item { Layout.fillWidth: true }
            NeonButton {
                visible: tasksDialog.task?.state === "running"
                text: "Detener"
                onClicked: tasksDialog.request({action: "stop", id: tasksDialog.selected})
            }
            NeonButton {
                visible: tasksDialog.trying
                text: "Detener pruebas"
                onClicked: tasksDialog.request({action: "stop_test", id: tasksDialog.selected})
            }
            NeonButton {
                visible: tasksDialog.task !== null && !tasksDialog.trying && !["running", "accepted"].includes(tasksDialog.task.state)
                text: "Probar"
                Accessible.description: "Ejecuta un comando sobre una copia desechable de estos cambios"
                enabled: !!tasksDialog.review?.files.length
                onClicked: trial.ask(tasksDialog.task)
            }
            NeonButton {
                visible: tasksDialog.task !== null && !tasksDialog.trying && tasksDialog.task.state !== "running"
                text: "Descartar"
                onClicked: confirm.ask(tasksDialog.task)
            }
            NeonButton {
                visible: tasksDialog.task !== null && !tasksDialog.trying && !["running", "accepted"].includes(tasksDialog.task.state)
                text: "Aceptar"
                Accessible.description: "Pasa estos cambios a tu proyecto, sin commit"
                enabled: !!tasksDialog.review?.files.length
                onClicked: tasksDialog.request({action: "accept", id: tasksDialog.selected, digest: tasksDialog.review.digest})
            }
            NeonButton { visible: !tasksDialog.task; text: "Cerrar"; onClicked: tasksDialog.close() }
        }
    }
}
