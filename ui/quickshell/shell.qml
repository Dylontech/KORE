import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

Window {
    id: window
    visible: true
    width: 420
    height: 760
    minimumWidth: 360
    minimumHeight: 600
    color: theme.background
    title: "Kore · panel aislado"

    onClosing: function(close) {
        close.accepted = false
        window.visible = false
    }

    IpcHandler {
        target: "kore"
        function approvalProtocol(): string { return "send-apply-v1" }
        function toggle() {
            window.visible = !window.visible
            if (window.visible) window.requestActivate()
        }
        function show() {
            window.visible = true
            window.requestActivate()
        }
        function hide() { window.visible = false }
    }

    Theme { id: theme }
    MockTransport { id: mock }
    CliTransport { id: cli }

    property bool useMock: Quickshell.env("KORE_UI_MOCK") !== "0"
    property string sessionId: "panel-" + Math.random().toString(36).slice(2, 10)
    property string provider: useMock ? "fake" : "desconocido"
    property bool serviceAvailable: useMock
    property bool pending: false
    property double sentAt: 0
    property int waitingSeconds: 0
    onPendingChanged: {
        sentAt = Date.now()
        waitingSeconds = 0
    }
    Timer {
        running: window.pending && window.visible
        interval: 1000
        repeat: true
        onTriggered: window.waitingSeconds = Math.floor((Date.now() - window.sentAt) / 1000)
    }
    readonly property bool busy: pending || (!useMock && cli.busy)
    readonly property bool remoteProvider: !useMock && ["deepseek", "gemini", "gpt", "grok"].includes(provider)
    readonly property bool canRetry: retryingService || (messages.count > 0 && messages.get(messages.count - 1).error)
    property string pendingRequestId: ""
    property var pendingResumeAfter: null
    property string errorMessage: ""
    property bool retryingService: false
    property string copyNotice: ""
    property string approvalScope: ""
    property string approvalReason: ""
    property string approvalKind: ""
    property string approvalToken: ""
    property var advanced: ({})
    onBusyChanged: if (!busy && approvalToken) approvalDialog.open()
    property string settingsProvider: "ollama"
    property string settingsModel: ""
    property string settingsEndpoint: ""
    property bool settingsApiKeySet: false
    property bool savingSettings: false
    property var availableModels: []
    property bool modelsLoading: false

    function transport() { return useMock ? mock : cli }
    function newRequestId() { return "turn-" + Math.random().toString(36).slice(2, 10) }
    function sendMessage() {
        const message = composer.text.trim()
        if (!message || busy || approvalToken || composer.inputMethodComposing) return
        composer.clear()
        submitMessage(message, null)
    }
    function editMessage(row) {
        if (busy || approvalToken || row < 0 || row >= messages.count) return
        const original = messages.get(row)
        if (original.author !== "Tú" || original.pending) return
        editDialog.row = row
        editField.text = original.body
        editDialog.open()
    }
    function submitMessage(message, resumeAfter) {
        const requestId = newRequestId()
        pendingRequestId = requestId
        pendingResumeAfter = resumeAfter
        pending = true
        errorMessage = ""
        messages.append({author: "Tú", body: message, pending: true, error: false,
                         edited: resumeAfter !== null, turnId: requestId})
        transport().chat(sessionId, requestId, message, null, null, resumeAfter)
        Qt.callLater(function() { history.positionViewAtEnd() })
    }
    function clearConversation() {
        if (busy || messages.count === 0) return
        clearDialog.open()
    }
    function addReply(session, requestId, reply, source) {
        if (session !== sessionId || requestId !== pendingRequestId) return
        const follow = history.atYEnd
        messages.setProperty(messages.count - 1, "pending", false)
        messages.append({author: "Kore", body: reply, pending: false, error: false,
                         edited: false, turnId: requestId})
        if (!approvalKind) {
            provider = source
            serviceAvailable = true
        }
        approvalKind = ""
        pending = false
        retryingService = false
        errorMessage = ""
        if (follow) Qt.callLater(function() { history.positionViewAtEnd() })
    }
    function failMessage(requestId, message) {
        if (!pending || requestId !== pendingRequestId) return
        if (messages.count > 0) {
            messages.setProperty(messages.count - 1, "pending", false)
            messages.setProperty(messages.count - 1, "error", true)
        }
        approvalKind = ""
        errorMessage = message
        retryingService = false
        pending = false
    }
    function failService(message) {
        serviceAvailable = false
        provider = "sin conexión"
        errorMessage = message
        retryingService = true
        pending = false
    }
    function retryLastMessage() {
        if (busy || messages.count === 0) return
        const last = messages.get(messages.count - 1)
        if (!last.error) return
        messages.setProperty(messages.count - 1, "pending", true)
        messages.setProperty(messages.count - 1, "error", false)
        errorMessage = ""
        retryingService = false
        pending = true
        transport().chat(sessionId, pendingRequestId, last.body, null, null, pendingResumeAfter)
    }
    function retryError() {
        if (retryingService) {
            errorMessage = ""
            transport().health()
        } else {
            retryLastMessage()
        }
    }

    function decideApproval(decision) {
        if (!approvalToken || busy || !messages.count) return
        const token = approvalToken
        approvalToken = ""
        approvalReason = ""
        approvalScope = ""
        const last = messages.get(messages.count - 1)
        messages.setProperty(messages.count - 1, "pending", true)
        pending = true
        errorMessage = ""
        transport().chat(sessionId, pendingRequestId, last.body, decision, token)
    }

    function selectSettingsMode() {
        const source = advancedOnly.checked ? (advanced.provider || "deepseek") : settingsProvider
        providerBox.currentIndex = Math.max(0, providerBox.model.indexOf(source))
        resetProviderFields(providerBox.currentText)
    }

    function resetProviderFields(source) {
        keyField.text = ""
        const saved = source === (advancedOnly.checked ? advanced.provider : settingsProvider)
        const model = saved ? (advancedOnly.checked ? advanced.model : settingsModel) : ""
        endpointField.text = saved ? (advancedOnly.checked ? advanced.endpoint : settingsEndpoint) : defaultEndpointFor(source)
        availableModels = model ? [model] : []
        modelBox.editText = model
    }

    function refreshModels() {
        modelsLoading = true
        const providerName = providerBox.currentText
        let endpoint = endpointField.text.trim()
        if (!endpoint) {
            endpoint = defaultEndpointFor(providerName)
            endpointField.text = endpoint
        }
        transport().models(providerName, modelBox.editText.trim(), endpoint, keyField.valueForRequest)
    }

    function defaultEndpointFor(providerName) {
        const endpoints = {
            ollama: "http://127.0.0.1:11434",
            deepseek: "https://api.deepseek.com/v1",
            gemini: "https://generativelanguage.googleapis.com/v1beta",
            gpt: "https://api.openai.com/v1",
            grok: "https://api.x.ai/v1"
        }
        return endpoints[providerName] || ""
    }

    Connections {
        target: window.transport()
        function onSettingsFinished(source, model, endpoint, keySet, taskSettings) {
            advanced = taskSettings
            settingsProvider = source
            settingsModel = model
            settingsEndpoint = endpoint || defaultEndpointFor(source)
            settingsApiKeySet = keySet
            if (savingSettings) {
                savingSettings = false
                provider = source
                serviceAvailable = true
                retryingService = false
                errorMessage = ""
                if (messages.count && messages.get(messages.count - 1).error)
                    errorMessage = "Revisa el proveedor antes de reenviar el mensaje."
                copyNotice = useMock ? "Configuración simulada" : "Configuración guardada"
                copyNoticeTimer.restart()
                return
            }
            if (!settingsDialog.visible) return
            selectSettingsMode()
        }
        function onModelsFinished(source, models) {
            modelsLoading = false
            if (!settingsDialog.visible || source !== providerBox.currentText) return
            const selected = modelBox.editText.trim()
            availableModels = selected && !models.includes(selected) ? [selected].concat(models) : models
            modelBox.currentIndex = selected ? availableModels.indexOf(selected) : (models.length ? 0 : -1)
            errorMessage = ""
        }
        function onHealthFinished(available, source) {
            serviceAvailable = available
            provider = available ? source : "sin conexión"
            if (available && retryingService) {
                errorMessage = ""
                retryingService = false
            }
        }
        function onChatFinished(session, requestId, reply, source) { addReply(session, requestId, reply, source) }
        function onChatFailed(requestId, message) { failMessage(requestId, message) }
        function onApprovalRequired(session, requestId, reason, scope, kind, token) {
            if (session !== sessionId || requestId !== pendingRequestId || !pending) return
            messages.setProperty(messages.count - 1, "pending", false)
            approvalReason = reason
            approvalScope = scope
            approvalKind = kind
            approvalToken = token
            pending = false
        }
        function onOperationFailed(operation, requestId, message) {
            if (operation === "health") failService(message)
            else if (operation === "models") { modelsLoading = false; errorMessage = message }
            else if (operation === "settings" || operation === "save-settings") {
                savingSettings = false
                errorMessage = message
            } else if (operation === "clear") errorMessage = message
            else failMessage(requestId, message)
        }
        function onClearFinished(session) {
            if (session === sessionId) {
                messages.clear()
                errorMessage = ""
                retryingService = false
            }
        }
    }

    ListModel { id: messages }

    Component.onCompleted: transport().health()

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            Label { text: "Kore"; color: theme.text; font.pixelSize: 24; font.bold: true }
            Label {
                text: cli.operation === "health" ? "Conectando…" : (serviceAvailable ? "● conectada" : "● sin conexión")
                color: cli.operation === "health" ? theme.muted : (serviceAvailable ? theme.accent : theme.danger)
                Layout.alignment: Qt.AlignVCenter
            }
            Item { Layout.fillWidth: true }
            Label { text: useMock ? "Simulación" : (serviceAvailable ? provider : ""); color: theme.muted }
            Button {
                text: "⚙"
                Accessible.name: "Configuración de proveedores"
                enabled: !busy
                onClicked: settingsDialog.open()
            }
        }

        Label {
            visible: copyNotice !== ""
            text: copyNotice
            color: theme.accent
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignRight
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(92, identity.implicitHeight + 32)
            radius: theme.radius
            color: theme.surface
            RowLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 14
                Rectangle { Layout.preferredWidth: 52; Layout.preferredHeight: 52; radius: 26; color: theme.accent
                    Label { anchors.centerIn: parent; text: "K"; color: theme.background; font.pixelSize: 28; font.bold: true }
                }
                ColumnLayout {
                    id: identity
                    Layout.fillWidth: true
                    Label { text: "Hola, soy Kore"; color: theme.text; font.bold: true; font.pixelSize: 16 }
                    Label {
                        Layout.fillWidth: true
                        text: remoteProvider ? "API externa: " + provider + " recibe tus mensajes y el contexto de este chat."
                                             : "Tu espacio local de conversación"
                        color: theme.muted
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }

        Label {
            visible: messages.count === 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            text: "¿En qué trabajamos hoy?"
            color: theme.muted
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            font.pixelSize: 20
        }

        ListView {
            id: history
            visible: messages.count > 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            model: messages
            spacing: 10
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: Rectangle {
                width: history.width
                radius: theme.radius
                color: author === "Kore" ? theme.surface : theme.surfaceRaised
                implicitHeight: messageColumn.implicitHeight + 22
                Column {
                    id: messageColumn
                    anchors.fill: parent
                    anchors.margins: 11
                    spacing: 5
                    RowLayout {
                        width: parent.width
                        Label {
                            text: author + (model.pending ? " · esperando respuesta · " + window.waitingSeconds + " s"
                                                          : model.error ? " · error" : model.edited ? " · editado" : "")
                            color: model.pending ? theme.muted : (model.error ? theme.danger : theme.accent)
                            font.bold: true
                            Layout.fillWidth: true
                        }
                        Button {
                            visible: author === "Tú" && !model.pending
                            enabled: !window.busy && !window.approvalToken
                            text: "Editar"
                            Accessible.name: "Editar mensaje enviado"
                            onClicked: window.editMessage(index)
                        }
                        Button {
                            visible: author === "Kore" && !model.pending && !model.error
                            text: "Copiar"
                            Accessible.name: "Copiar respuesta de Kore"
                            onClicked: {
                                responseText.selectAll()
                                responseText.copy()
                                responseText.deselect()
                                copyNotice = "Respuesta copiada"
                                copyNoticeTimer.restart()
                            }
                        }
                    }
                    TextEdit { id: responseText; text: body; textFormat: TextEdit.PlainText; color: theme.text; wrapMode: TextEdit.Wrap; width: parent.width; readOnly: true; selectByMouse: true; selectByKeyboard: true; Accessible.name: author + " mensaje" }
                }
            }
        }

        RowLayout {
            visible: errorMessage !== ""
            Layout.fillWidth: true
            Label { text: errorMessage; textFormat: Text.PlainText; color: theme.danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Button { text: "Reintentar"; visible: canRetry; enabled: !busy; Accessible.name: "Reintentar operación"; onClicked: retryError() }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 126
            radius: theme.radius
            color: theme.surface
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 10
                TextArea {
                    id: composer
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    placeholderText: "Escribe un mensaje…"
                    color: theme.text
                    placeholderTextColor: theme.muted
                    wrapMode: TextEdit.Wrap
                    background: null
                    Accessible.name: "Mensaje para Kore"
                    Keys.onPressed: function(event) {
                        if (event.key === Qt.Key_Return && !inputMethodComposing && !(event.modifiers & Qt.ShiftModifier)) {
                            event.accepted = true
                            sendMessage()
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    Button { text: "Limpiar"; enabled: !busy && messages.count > 0; Accessible.name: "Limpiar conversación"; onClicked: clearConversation() }
                    Button { text: pending ? "Enviando…" : "Enviar"; enabled: !busy && composer.text.trim() !== ""; Accessible.name: "Enviar mensaje"; onClicked: sendMessage() }
                }
            }
        }
    }

    Timer {
        id: copyNoticeTimer
        interval: 1800
        onTriggered: copyNotice = ""
    }

    Dialog {
        id: settingsDialog
        palette.window: theme.surface
        palette.windowText: theme.text
        title: "Proveedor y modelo"
        modal: true
        anchors.centerIn: parent
        width: Math.min(400, window.width - 24)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            advancedOnly.checked = false
            standardButton(Dialog.Ok).enabled = Qt.binding(function() {
                return modelBox.editText.trim() !== "" && !modelsLoading && !window.busy && !(advancedOnly.checked && keyField.localProvider)
            })
            keyField.text = ""
            transport().settings()
        }
        onRejected: keyField.text = ""
        onAccepted: {
            const model = modelBox.editText.trim()
            savingSettings = true
            transport().saveSettings(providerBox.currentText, model, endpointField.text.trim(), keyField.valueForRequest, advancedOnly.checked)
            keyField.text = ""
        }
        contentItem: ColumnLayout {
            enabled: !modelsLoading && (useMock || cli.operation !== "settings")
            spacing: 6
            CheckBox {
                id: advancedOnly
                text: "Configurar API para tareas avanzadas"
                onToggled: window.selectSettingsMode()
            }
            Label { text: advancedOnly.checked ? "Proveedor avanzado" : "Proveedor del chat"; color: theme.text }
            ComboBox {
                id: providerBox
                Layout.fillWidth: true
                model: ["ollama", "deepseek", "gemini", "gpt", "grok"]
                onCurrentTextChanged: if (settingsDialog.visible) window.resetProviderFields(currentText)
            }
            Label { text: "Modelo"; color: theme.text }
            ComboBox {
                id: modelBox
                Layout.fillWidth: true
                editable: true
                model: availableModels
                onEditTextChanged: if (keyField) keyField.text = ""
            }
            Button { text: modelsLoading ? "Consultando…" : "Detectar modelos"; onClicked: refreshModels() }
            Label { text: "Dirección del servicio"; color: theme.text }
            TextField { id: endpointField; Layout.fillWidth: true; placeholderText: "Endpoint"; onTextEdited: keyField.text = "" }
            TextField {
                id: keyField
                Layout.fillWidth: true
                readonly property bool localProvider: providerBox.currentText === "ollama"
                readonly property string valueForRequest: localProvider ? "" : text.trim()
                readonly property bool savedKey: advancedOnly.checked
                    ? advanced.keySet === true && providerBox.currentText === advanced.provider
                        && modelBox.editText.trim() === advanced.model && endpointField.text.trim() === advanced.endpoint
                    : settingsApiKeySet && providerBox.currentText === settingsProvider
                        && modelBox.editText.trim() === settingsModel && endpointField.text.trim() === settingsEndpoint
                enabled: !localProvider
                placeholderText: localProvider ? "Ollama no necesita clave" :
                    (savedKey ? "Clave guardada (dejar vacío para conservarla)" : "API key")
                echoMode: TextInput.Password
            }
            Label {
                Layout.fillWidth: true
                text: advancedOnly.checked ? "Elige una API externa. Se usará solo con tu permiso, sin cambiar el chat habitual."
                    : keyField.localProvider ? "Ollama es local. API avanzada: " + (advanced.model || "sin configurar")
                    : "Elige el modelo antes de pegar la clave. Los mensajes nuevos se enviarán a esta API."
                textFormat: Text.PlainText
                color: theme.muted
                wrapMode: Text.Wrap
            }
            Label {
                Layout.fillWidth: true
                visible: errorMessage !== ""
                text: errorMessage
                color: theme.danger
                wrapMode: Text.Wrap
            }
        }
    }

    Dialog {
        id: editDialog
        property int row: -1
        readonly property bool canSubmit: row >= 0 && row < messages.count && !window.busy
            && !window.approvalToken && !editField.inputMethodComposing
            && editField.text.trim().length > 0 && editField.text.trim().length <= 4000
            && editField.text.trim() !== messages.get(row).body
        title: "Editar mensaje"
        modal: true
        anchors.centerIn: parent
        width: Math.min(400, window.width - 24)
        height: Math.min(390, window.height - 36)
        palette.window: theme.surface
        palette.windowText: theme.text
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Reenviar"
            standardButton(Dialog.Ok).enabled = Qt.binding(function() { return editDialog.canSubmit })
            standardButton(Dialog.Cancel).text = "Cancelar"
            editField.forceActiveFocus()
            editField.cursorPosition = editField.length
        }
        onAccepted: {
            if (!canSubmit) return
            // Failed requests have no reply in the service's conversation history.
            let previous = ""
            for (let i = row - 1; i >= 0; --i) {
                if (messages.get(i).author === "Kore") {
                    previous = messages.get(i).turnId
                    break
                }
            }
            const message = editField.text.trim()
            const first = row
            row = -1
            editField.clear()
            messages.remove(first, messages.count - first)
            window.submitMessage(message, previous)
        }
        onRejected: {
            row = -1
            editField.clear()
        }
        contentItem: ColumnLayout {
            ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                TextArea {
                    id: editField
                    Accessible.name: "Mensaje corregido"
                    textFormat: TextEdit.PlainText
                    wrapMode: TextEdit.Wrap
                    color: theme.text
                    selectByMouse: true
                    background: Rectangle { color: theme.background; radius: theme.radius }
                    Keys.onPressed: function(event) {
                        if (event.key === Qt.Key_Return && (event.modifiers & Qt.ControlModifier)) {
                            event.accepted = true
                            if (editDialog.canSubmit) editDialog.accept()
                        }
                    }
                }
            }
            Label {
                Layout.fillWidth: true
                text: editField.text.trim().length > 4000 ? "Máximo 4000 caracteres."
                    : editDialog.row < messages.count - 1
                        ? "Al reenviar se reemplazarán los mensajes posteriores. Los cambios en archivos no se deshacen."
                        : "Reenviar sustituirá el mensaje original."
                wrapMode: Text.Wrap
                color: editField.text.trim().length > 4000 ? theme.danger : theme.muted
            }
        }
    }

    Dialog {
        id: clearDialog
        anchors.centerIn: parent
        title: "Limpiar conversación"
        modal: true
        width: 320
        standardButtons: Dialog.Cancel | Dialog.Ok
        contentItem: Label {
            text: "Se eliminarán los mensajes de este panel. ¿Continuar?"
            color: theme.text
            wrapMode: Text.WordWrap
            padding: 18
        }
        onAccepted: transport().clear(sessionId)
    }


    Dialog {
        id: approvalDialog
        palette.window: theme.surface
        palette.windowText: theme.text
        anchors.centerIn: parent
        readonly property bool applying: window.approvalKind === "apply"
        title: applying ? "Revisar cambio en el sistema" : "Autorizar uso de API"
        modal: true
        width: Math.min(400, window.width - 24)
        height: Math.min(500, window.height - 36)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = applying ? "Aplicar cambio" : "Enviar a la API"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
            reviewScroll.contentItem.contentY = 0
        }
        contentItem: ColumnLayout {
            Label {
                Layout.fillWidth: true
                text: window.approvalReason
                textFormat: Text.PlainText
                color: approvalDialog.applying ? theme.danger : theme.accent
                font.bold: true
                wrapMode: Text.Wrap
            }
            ScrollView {
                id: reviewScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                TextArea {
                    text: window.approvalScope
                    textFormat: TextEdit.PlainText
                    color: theme.text
                    background: Rectangle { color: theme.background; radius: theme.radius }
                    readOnly: true
                    selectByMouse: true
                    wrapMode: TextEdit.Wrap
                }
            }
            Label {
                Layout.fillWidth: true
                text: approvalDialog.applying ? "Autorizas solo esta operación. No se enviarán más datos a la API."
                                              : "Enviar no autoriza cambios en tu equipo."
                color: theme.muted
                wrapMode: Text.Wrap
            }
        }
        onAccepted: decideApproval(approvalKind)
        onRejected: decideApproval("cancel")
    }
}
