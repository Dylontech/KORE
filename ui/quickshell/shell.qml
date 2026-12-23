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
    property string pendingRequestId: ""
    property string errorMessage: ""
    property bool retryingService: false
    property string copyNotice: ""
    property string approvalScope: ""
    property string settingsProvider: "ollama"
    property string settingsModel: ""
    property string settingsEndpoint: ""
    property bool settingsApiKeySet: false

    function transport() { return useMock ? mock : cli }
    function newRequestId() { return "turn-" + Math.random().toString(36).slice(2, 10) }
    function sendMessage() {
        const message = composer.text.trim()
        if (!message || pending) return
        const requestId = newRequestId()
        pendingRequestId = requestId
        pending = true
        errorMessage = ""
        messages.append({author: "Tú", body: message, pending: true, error: false})
        composer.clear()
        transport().chat(sessionId, requestId, message)
        Qt.callLater(function() { history.positionViewAtEnd() })
    }
    function clearConversation() {
        if (pending || messages.count === 0) return
        clearDialog.open()
    }
    function addReply(session, requestId, reply, source) {
        if (session !== sessionId || requestId !== pendingRequestId) return
        messages.set(messages.count - 1, {author: "Tú", body: messages.get(messages.count - 1).body, pending: false, error: false})
        messages.append({author: "Kore", body: reply, pending: false, error: false})
        provider = source
        pending = false
        retryingService = false
        errorMessage = ""
        Qt.callLater(function() { history.positionViewAtEnd() })
    }
    function failMessage(requestId, message) {
        if (requestId !== pendingRequestId) return
        if (messages.count > 0) {
            const last = messages.get(messages.count - 1)
            messages.set(messages.count - 1, {author: last.author, body: last.body, pending: false, error: true})
        }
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
        if (pending || messages.count === 0) return
        const last = messages.get(messages.count - 1)
        if (!last.error) return
        const requestId = newRequestId()
        pendingRequestId = requestId
        messages.set(messages.count - 1, {author: last.author, body: last.body, pending: true, error: false})
        errorMessage = ""
        retryingService = false
        pending = true
        transport().chat(sessionId, requestId, last.body)
    }
    function retryError() {
        if (retryingService) {
            errorMessage = ""
            transport().health()
        } else {
            retryLastMessage()
        }
    }

    function approveExternalPlan() {
        if (messages.count === 0) return
        const last = messages.get(messages.count - 1)
        const requestId = newRequestId()
        pendingRequestId = requestId
        messages.set(messages.count - 1, {author: last.author, body: last.body, pending: true, error: false})
        pending = true
        errorMessage = ""
        transport().chat(sessionId, requestId, last.body, true)
    }

    Connections {
        target: mock
        function onHealthFinished(available, source) { serviceAvailable = available; provider = source }
        function onChatFinished(session, requestId, reply, source) { addReply(session, requestId, reply, source) }
        function onChatFailed(requestId, message) { failMessage(requestId, message) }
        function onApprovalRequired(_session, _requestId, reason, scope) {
            if (messages.count > 0) {
                const last = messages.get(messages.count - 1)
                messages.set(messages.count - 1, {author: last.author, body: last.body, pending: false, error: true})
            }
            pending = false
            errorMessage = reason
            approvalScope = scope
            approvalDialog.open()
        }
        function onOperationFailed(operation, requestId, message) {
            if (operation === "health") failService(message)
            else failMessage(requestId, message)
        }
        function onClearFinished(session) {
            if (session === sessionId) {
                messages.clear()
                errorMessage = ""
                retryingService = false
            }
        }
        function onSettingsFinished(source, model, endpoint, keySet) {
            settingsProvider = source
            settingsModel = model
            settingsEndpoint = endpoint
            settingsApiKeySet = keySet
        }
    }
    Connections {
        target: cli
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
        function onApprovalRequired(_session, _requestId, reason, scope) {
            if (messages.count > 0) {
                const last = messages.get(messages.count - 1)
                messages.set(messages.count - 1, {author: last.author, body: last.body, pending: false, error: true})
            }
            pending = false
            errorMessage = reason
            approvalScope = scope
            approvalDialog.open()
        }
        function onOperationFailed(operation, requestId, message) {
            if (operation === "health") failService(message)
            else failMessage(requestId, message)
        }
        function onClearFinished(session) {
            if (session === sessionId) {
                messages.clear()
                errorMessage = ""
                retryingService = false
            }
        }
        function onSettingsFinished(source, model, endpoint, keySet) {
            settingsProvider = source
            settingsModel = model
            settingsEndpoint = endpoint
            settingsApiKeySet = keySet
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
            Label { text: serviceAvailable ? "● conectada" : "● sin conexión"; color: serviceAvailable ? theme.accent : theme.danger; Layout.alignment: Qt.AlignVCenter }
            Item { Layout.fillWidth: true }
            Label { text: useMock ? "Simulación" : provider; color: theme.muted }
            Button {
                text: "⚙"
                Accessible.name: "Configuración de proveedores"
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
            Layout.preferredHeight: 92
            radius: theme.radius
            color: theme.surface
            RowLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 14
                Rectangle { width: 52; height: 52; radius: 26; color: theme.accent
                    Label { anchors.centerIn: parent; text: "K"; color: theme.background; font.pixelSize: 28; font.bold: true }
                }
                ColumnLayout {
                    Label { text: "Hola, soy Kore"; color: theme.text; font.bold: true; font.pixelSize: 16 }
                    Label { text: "Tu espacio local de conversación"; color: theme.muted; wrapMode: Text.WordWrap }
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
            onCountChanged: Qt.callLater(function() { positionViewAtEnd() })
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
                        Label { text: author + (pending ? " · enviando…" : (error ? " · error" : "")); color: pending ? theme.muted : (error ? theme.danger : theme.accent); font.bold: true; Layout.fillWidth: true }
                        Button {
                            visible: author === "Kore" && !pending && !error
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
                    TextEdit { id: responseText; text: body; color: theme.text; wrapMode: TextEdit.Wrap; width: parent.width; readOnly: true; selectByMouse: true; selectByKeyboard: true; Accessible.name: author + " mensaje" }
                }
            }
        }

        RowLayout {
            visible: errorMessage !== ""
            Layout.fillWidth: true
            Label { text: errorMessage; color: theme.danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Button { text: "Reintentar"; enabled: !pending; Accessible.name: "Reintentar operación"; onClicked: retryError() }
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
                        if (event.key === Qt.Key_Return && !(event.modifiers & Qt.ShiftModifier)) {
                            event.accepted = true
                            sendMessage()
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Item { Layout.fillWidth: true }
                    Button { text: "Limpiar"; enabled: !pending && messages.count > 0; Accessible.name: "Limpiar conversación"; onClicked: clearConversation() }
                    Button { text: pending ? "Enviando…" : "Enviar"; enabled: !pending && composer.text.trim() !== ""; Accessible.name: "Enviar mensaje"; onClicked: sendMessage() }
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
        title: "Configuración de API"
        modal: true
        width: 380
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: transport().settings()
        onAccepted: {
            settingsProvider = providerBox.currentText
            transport().saveSettings(settingsProvider, modelField.text.trim(), endpointField.text.trim(), keyField.text)
            errorMessage = "Configuración guardada"
        }
        contentItem: ColumnLayout {
            spacing: 10
            Label { text: "Proveedor"; color: theme.text }
            ComboBox {
                id: providerBox
                Layout.fillWidth: true
                model: ["ollama", "deepseek", "gemini", "gpt", "grok"]
                currentIndex: Math.max(0, model.indexOf(settingsProvider))
            }
            TextField { id: modelField; Layout.fillWidth: true; text: settingsModel; placeholderText: "Modelo" }
            TextField { id: endpointField; Layout.fillWidth: true; text: settingsEndpoint; placeholderText: "Endpoint" }
            TextField {
                id: keyField
                Layout.fillWidth: true
                placeholderText: settingsApiKeySet ? "Clave guardada (dejar vacío para conservarla)" : "API key"
                echoMode: TextInput.Password
            }
            Label {
                Layout.fillWidth: true
                text: "La clave se guarda localmente con permisos privados."
                color: theme.muted
                wrapMode: Text.WordWrap
            }
        }
    }

    Dialog {
        id: clearDialog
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
        title: "Autorizar planificación externa"
        modal: true
        width: 360
        standardButtons: Dialog.Cancel | Dialog.Ok
        contentItem: Label {
            text: "Esta solicitud puede modificar el sistema o interactuar con aplicaciones.\n\n" + approvalScope + "\n\nLa API externa solo elaborará un plan; Kore no ejecutará cambios automáticamente."
            color: theme.text
            wrapMode: Text.WordWrap
            padding: 18
        }
        onAccepted: {
            errorMessage = ""
            approveExternalPlan()
        }
    }
}

