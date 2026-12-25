import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

Window {
    id: window
    visible: useMock || Quickshell.env("KORE_START_HIDDEN") !== "1"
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
    onVisibleChanged: if (ready && !visible) resetPanel()

    IpcHandler {
        id: panelIpc
        target: "kore"
        function approvalProtocol(): string { return "send-apply-launch-search-desktop-routine-v1" }
        function chatMode(): string { return window.savedId ? "saved" : "temporary" }
        function voiceStatus(): string {
            if (voice.failure) return "error"
            return !voice.listening ? "off" : voice.ready ? voice.mode : "starting"
        }
        function startVoice(): string {
            if (window.useMock) return "Simulación: cierra esta instancia para usar el panel real."
            voice.listening = true
            return voiceStatus()
        }
        function stopVoice() { voice.listening = false }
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
    VoiceInput {
        id: voice
        reviewing: !!window.approvalToken && window.approvalKind !== "routine"
            && approvalDialog.opened && window.visible && window.active
        paused: window.busy || (!!window.approvalToken && !reviewing)
            || window.voiceCorrectionPending || settingsDialog.visible || chatsDialog.visible || clearDialog.visible
            || sourceDialog.visible || editDialog.visible || deleteDialog.visible
        onWake: {
            window.visible = true
            window.requestActivate()
        }
        onDictationFailed: function(reason) {
            if (window.visible) window.errorMessage = reason
        }
        onMessage: function(text) {
            if (!window.visible || window.busy || window.approvalToken) return
            if (!composer.text.trim()) {
                composer.clear()
                dictatedDraft = ""
                errorMessage = ""
                if (voice.transcription) {
                    copyNotice = voice.transcription === "remote"
                        ? "Dictado transcrito por API y enviado automáticamente."
                        : "API de voz no disponible; dictado local enviado automáticamente."
                    copyNoticeTimer.restart()
                    submitMessage(text, null, "voice")
                } else if (window.remoteProvider && window.voiceCorrectionEnabled) {
                    voiceCorrectionId = newRequestId()
                    voiceCorrectionPending = true
                    voiceCorrectionAutoSend = true
                    voiceCorrectionSource = text
                    voiceCorrectionStart = -1
                    cli.voiceCorrect(voiceCorrectionId, text)
                    copyNotice = "Corrigiendo y enviando el dictado con " + provider + "."
                    copyNoticeTimer.restart()
                } else {
                    copyNotice = "Dictado enviado automáticamente."
                    copyNoticeTimer.restart()
                    submitMessage(text, null, "voice")
                }
                return
            }
            const separator = composer.text.length && !composer.text.endsWith("\n") ? "\n" : ""
            voiceCorrectionStart = composer.length + separator.length
            voiceCorrectionSource = text
            const voiceOnly = composer.text.trim() === "" || composer.text === dictatedDraft
            composer.insert(composer.length, separator + text)
            if (voiceOnly) dictatedDraft = composer.text
            composer.cursorPosition = composer.length
            composer.forceActiveFocus()
            if (voice.transcription) {
                errorMessage = ""
                copyNotice = voice.transcription === "remote"
                    ? "Dictado transcrito por API y agregado al borrador."
                    : "Falló la API de voz; el dictado local se agregó al borrador."
            } else if (window.remoteProvider && window.voiceCorrectionEnabled) {
                voiceCorrectionId = newRequestId()
                voiceCorrectionPending = true
                voiceCorrectionAutoSend = false
                cli.voiceCorrect(voiceCorrectionId, text)
                copyNotice = "Enviando solo el texto del dictado a " + provider + " para corregirlo."
            } else {
                copyNotice = "Dictado agregado al borrador; pulsa Enviar cuando esté listo."
            }
            copyNoticeTimer.restart()
        }
        onDecision: function(approved) {
            if (!reviewing || window.busy) return
            if (approved) approvalDialog.accept()
            else approvalDialog.reject()
        }
        onFailureChanged: if (failure) window.visible = true
    }

    property bool useMock: Quickshell.env("KORE_UI_MOCK") !== "0"
    property bool ready: false
    property string temporaryId: newTemporaryId()
    property string savedId: ""
    property string currentTitle: ""
    readonly property string sessionId: savedId || temporaryId
    property var views: ({})
    property var dismissedChats: null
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
    property bool voiceCorrectionEnabled: false
    readonly property string dictationPrivacy:
        "La activación y los permisos son locales. En modo 100 % API se envía cada dictado; en híbrido, solo si hay poca confianza."
        + (voiceCorrectionEnabled && remoteProvider ? " El texto local se puede enviar a " + provider + " para corregirlo." : "")
        + " Un dictado sin borrador se envía al terminar; si ya escribiste texto, se agrega para revisión."
    property string dictatedDraft: ""
    property string pendingSource: "text"
    property bool voiceCorrectionPending: false
    property bool voiceCorrectionAutoSend: false
    property string voiceCorrectionId: ""
    property string voiceCorrectionSource: ""
    property int voiceCorrectionStart: -1
    property string approvalScope: ""
    property string approvalReason: ""
    property string approvalKind: ""
    property string approvalToken: ""
    property var advanced: ({})
    property var speechSettings: ({mode: "local"})
    onBusyChanged: {
        if (!busy && dismissedChats) Qt.callLater(releaseChats)
        if (!busy && approvalToken && visible) approvalDialog.open()
    }
    property string settingsProvider: "ollama"
    property string settingsModel: ""
    property string settingsEndpoint: ""
    property bool settingsApiKeySet: false
    property bool savingSettings: false
    property var availableModels: []
    property bool modelsLoading: false

    function transport() { return useMock ? mock : cli }
    function newTemporaryId() { return "panel-" + Date.now() + "-" + Math.random().toString(36).slice(2, 10) }
    function releaseChats() {
        if (busy || !dismissedChats) return
        const payload = dismissedChats
        dismissedChats = null
        transport().chats(payload)
    }
    function finishVoiceCorrection(requestId, text) {
        if (!voiceCorrectionPending || requestId !== voiceCorrectionId) return
        voiceCorrectionPending = false
        voiceCorrectionId = ""
        const correction = text.trim()
        const autoSend = voiceCorrectionAutoSend
        voiceCorrectionAutoSend = false
        const start = voiceCorrectionStart
        const source = voiceCorrectionSource
        voiceCorrectionSource = ""
        voiceCorrectionStart = -1
        if (!correction) {
            errorMessage = "El proveedor devolvió una corrección vacía; se conserva la transcripción local."
            if (autoSend && source) {
                copyNotice = "Corrección vacía; enviando el dictado local."
                copyNoticeTimer.restart()
                submitMessage(source, null, "voice")
            }
            return
        }
        if (autoSend) {
            copyNotice = "Dictado corregido y enviado automáticamente."
            copyNoticeTimer.restart()
            submitMessage(correction, null, "voice")
            return
        }
        const end = start + source.length
        const currentText = composer.text
        if (start < 0 || currentText.slice(start, end) !== source) {
            copyNotice = "El borrador cambió durante la corrección; se conserva el texto local."
        } else {
            const cursor = composer.cursorPosition
            const delta = correction.length - source.length
            const voiceOnly = currentText === dictatedDraft
            composer.text = currentText.slice(0, start) + correction + currentText.slice(end)
            if (voiceOnly) dictatedDraft = composer.text
            composer.cursorPosition = Math.max(0, Math.min(composer.length,
                cursor <= start ? cursor : cursor >= end ? cursor + delta : start + correction.length))
            copyNotice = "Dictado corregido por " + provider + "; revisa antes de Enviar."
        }
        copyNoticeTimer.restart()
    }
    function resetPanel() {
        voice.cancelDictation()
        if (messages.count || views[temporaryId])
            dismissedChats = {action: "dismiss", source_id: temporaryId, chat_id: savedId || null}
        approvalToken = ""
        approvalReason = ""
        approvalScope = ""
        approvalKind = ""
        approvalDialog.close()
        sourceDialog.close()
        sourceDialog.address = ""
        editDialog.reject()
        settingsDialog.close()
        keyField.clear()
        audioForm.apiKey = ""
        clearDialog.close()
        deleteDialog.close()
        deleteDialog.chat = {}
        chatsDialog.close()
        chatsDialog.items = []
        chatName.clear()
        views = {}
        temporaryId = newTemporaryId()
        savedId = ""
        currentTitle = ""
        messages.clear()
        composer.clear()
        pendingRequestId = ""
        pendingResumeAfter = null
        errorMessage = ""
        retryingService = false
        copyNotice = ""
        voiceCorrectionPending = false
        voiceCorrectionAutoSend = false
        voiceCorrectionId = ""
        voiceCorrectionSource = ""
        voiceCorrectionStart = -1
        pending = false
        releaseChats()
    }
    function switchChat(id, title, entries, deletingCurrent) {
        if ((busy && cli.operation !== "chats") || approvalToken) return
        chatsDialog.close()
        // Reopening the active saved chat should also refresh its transcript.
        if (!id && !savedId) return
        if (!deletingCurrent) {
            // Keep drafts, retry state and unsaved rows in this panel only.
            const rows = []
            const start = savedId ? Math.max(0, messages.count - 1) : 0
            for (let i = start; i < messages.count; ++i) {
                const row = messages.get(i)
                if (savedId && !row.error) continue
                rows.push({author: row.author, body: row.body, pending: false, error: row.error,
                           edited: row.edited, turnId: row.turnId})
            }
            views[sessionId] = {rows, draft: composer.text, dictatedDraft, pendingSource, error: errorMessage,
                                retry: retryingService, requestId: pendingRequestId, after: pendingResumeAfter}
        }
        savedId = id
        currentTitle = title
        const view = views[sessionId]
        delete views[sessionId]
        messages.clear()
        for (const entry of entries) {
            messages.append({author: "Tú", body: entry.question, pending: false, error: false,
                             edited: !!entry.edited, turnId: entry.turn_id})
            messages.append({author: "Kore", body: entry.answer, pending: false, error: false,
                             edited: false, turnId: entry.turn_id})
        }
        if (view) for (const row of view.rows) messages.append(row)
        composer.text = view ? view.draft : ""
        dictatedDraft = view?.dictatedDraft || ""
        pendingSource = view?.pendingSource || "text"
        errorMessage = view ? view.error : ""
        retryingService = view ? view.retry : false
        pendingRequestId = view ? view.requestId : ""
        pendingResumeAfter = view ? view.after : null
        composer.forceActiveFocus()
        Qt.callLater(history.showLatest)
    }
    function createChat() {
        const title = chatName.text.trim()
        if (!title || busy || approvalToken) return
        const payload = {action: "create", title}
        if (chatsDialog.includeHistory) {
            payload.source_id = temporaryId
            payload.entries = []
            for (let i = 1; i < messages.count; ++i) {
                const answer = messages.get(i)
                if (answer.author !== "Kore") continue
                const question = messages.get(i - 1)
                payload.entries.push({turn_id: answer.turnId, question: question.body,
                                      answer: answer.body, edited: question.edited})
            }
        }
        chatsDialog.failure = ""
        chatsDialog.savingTurns = payload.entries?.length || 0
        transport().chats(payload)
    }
    function newRequestId() { return "turn-" + Math.random().toString(36).slice(2, 10) }
    function sendMessage() {
        const message = composer.text.trim()
        if (!message || busy || approvalToken || composer.inputMethodComposing) return
        const source = composer.text === dictatedDraft ? "voice" : "text"
        composer.clear()
        submitMessage(message, null, source)
    }
    function editMessage(row) {
        if (busy || approvalToken || row < 0 || row >= messages.count) return
        const original = messages.get(row)
        if (original.author !== "Tú" || original.pending) return
        editDialog.row = row
        editField.text = original.body
        editDialog.open()
    }
    function submitMessage(message, resumeAfter, source) {
        pendingSource = source || "text"
        const requestId = newRequestId()
        pendingRequestId = requestId
        pendingResumeAfter = resumeAfter
        pending = true
        errorMessage = ""
        messages.append({author: "Tú", body: message, pending: true, error: false,
                         edited: resumeAfter !== null, turnId: requestId})
        transport().chat(sessionId, requestId, message, null, null, resumeAfter, pendingSource)
        Qt.callLater(history.showLatest)
    }
    function clearConversation() {
        if (busy || messages.count === 0) return
        clearDialog.open()
    }
    function addReply(session, requestId, reply, source) {
        if (session !== sessionId || requestId !== pendingRequestId) return
        const follow = history.atYEnd
        if (savedId && pendingResumeAfter !== null) {
            // Keep the old branch visible until the edited request has an answer.
            const last = messages.count - 1
            let first = last
            while (first > 0 && messages.get(first - 1).turnId !== pendingResumeAfter) --first
            if (first < last) messages.remove(first, last - first)
        }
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
        if (follow) Qt.callLater(history.showLatest)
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
        transport().chat(sessionId, pendingRequestId, last.body, null, null, pendingResumeAfter, pendingSource)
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
        const last = messages.get(messages.count - 1)
        approvalToken = ""
        if (decision === "cancel") {
            // Resending from the composer creates a new request and permission.
            if (approvalKind === "search" && !composer.text.length) {
                composer.text = last.body
                composer.cursorPosition = composer.length
            }
            approvalKind = ""
        }
        approvalReason = ""
        approvalScope = ""
        messages.setProperty(messages.count - 1, "pending", true)
        pending = true
        errorMessage = ""
        transport().chat(sessionId, pendingRequestId, last.body, decision, token, null, pendingSource)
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
        correctDictation.checked = saved && !advancedOnly.checked && voiceCorrectionEnabled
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
        function onSpeechSaved(speech) {
            savingSettings = false
            speechSettings = speech
            errorMessage = ""
            copyNotice = useMock ? "Configuración simulada" : "Voz guardada para el próximo dictado."
            copyNoticeTimer.restart()
        }
        function onSettingsFinished(source, model, endpoint, keySet, taskSettings, voiceCorrection, speech) {
            voiceCorrectionEnabled = voiceCorrection
            advanced = taskSettings
            speechSettings = speech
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
            settingsDialog.loaded = true
            audioForm.reset()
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
        function onHealthFinished(available, source, voiceCorrection) {
            voiceCorrectionEnabled = voiceCorrection
            serviceAvailable = available
            provider = available ? source : "sin conexión"
            if (available && retryingService) {
                errorMessage = ""
                retryingService = false
            }
        }
        function onChatFinished(session, requestId, reply, source) { addReply(session, requestId, reply, source) }
        function onChatFailed(requestId, message) { failMessage(requestId, message) }
        function onChatsFinished(data) {
            if (!window.visible || !chatsDialog.visible || data.action === "dismiss") return
            chatsDialog.openingId = ""
            if (data.action === "list") {
                chatsDialog.items = data.chats
            } else if (data.action === "delete") {
                delete views[data.chat_id]
                chatsDialog.items = chatsDialog.items.filter(item => item.chat_id !== data.chat_id)
                if (data.chat_id === savedId) switchChat("", "", [], true)
            } else if (!data.chat_id || !Array.isArray(data.entries)) {
                chatsDialog.failure = "No se pudo cargar la conversación. Vuelve a intentarlo."
            } else if (data.action === "create" && chatsDialog.savingTurns) {
                if (data.entries.length !== chatsDialog.savingTurns) {
                    chatsDialog.failure = "No se guardaron todos los mensajes. El temporal sigue abierto."
                    return
                }
                savedId = data.chat_id
                currentTitle = data.title
                temporaryId = newTemporaryId()
                chatsDialog.close()
                composer.forceActiveFocus()
            } else {
                switchChat(data.chat_id, data.title, data.entries, false)
            }
        }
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
            else if (operation === "voice-correct") {
                if (requestId !== voiceCorrectionId) return
                voiceCorrectionPending = false
                const autoSend = voiceCorrectionAutoSend
                const localText = voiceCorrectionSource
                voiceCorrectionAutoSend = false
                voiceCorrectionId = ""
                voiceCorrectionSource = ""
                voiceCorrectionStart = -1
                errorMessage = "No se pudo corregir el dictado con " + provider + ": " + message + " Se conserva la transcripción local."
                if (autoSend && localText) {
                    copyNotice = "Corrección remota fallida; enviando el dictado local."
                    copyNoticeTimer.restart()
                    submitMessage(localText, null, "voice")
                }
            }
            else if (operation === "settings" || operation === "save-settings" || operation === "save-stt") {
                savingSettings = false
                errorMessage = message
            } else if (operation === "chats") {
                chatsDialog.openingId = ""
                if (chatsDialog.visible) chatsDialog.failure = message
            } else if (operation === "clear") {
                if (cli.pendingSessionId === sessionId) errorMessage = message
            }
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
    Connections {
        target: cli
        function onVoiceCorrectionFinished(requestId, text) { finishVoiceCorrection(requestId, text) }
    }

    ListModel { id: messages }

    Component.onCompleted: {
        ready = true
        transport().health()
    }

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
                Accessible.name: "Configuración de chat y voz"
                enabled: !busy
                onClicked: settingsDialog.open()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: !window.useMock
            Label {
                Layout.fillWidth: true
                text: voiceCorrectionPending
                    ? "Corrigiendo el dictado con " + provider + "; solo se envía el texto."
                    : voice.status
                color: voiceCorrectionPending ? theme.accent
                    : voice.failure ? theme.danger : voice.listening ? theme.accent : theme.muted
                wrapMode: Text.Wrap
            }
            Button {
                id: micButton
                text: voice.listening ? "Apagar mic." : "Activar mic."
                Accessible.name: voice.listening ? "Apagar micrófono" : "Activar micrófono incluso con el panel oculto"
                ToolTip.visible: hovered
                ToolTip.text: "Escucha incluso con el panel oculto. " + window.dictationPrivacy
                onClicked: voice.listening = !voice.listening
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
                    Label {
                        Layout.fillWidth: true
                        text: currentTitle || "Chat temporal"
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: theme.text
                        font.bold: true
                        font.pixelSize: 16
                    }
                    Label {
                        Layout.fillWidth: true
                        text: (savedId ? (useMock ? "Guardado en simulación." : "Guardado en este equipo.")
                                       : "Se descarta al ocultar el panel.")
                            + (remoteProvider ? " La API de " + provider + " recibe tus mensajes y su contexto." : "")
                        color: theme.muted
                        wrapMode: Text.Wrap
                    }
                }
                Button {
                    id: chatsButton
                    text: "Chats"
                    Accessible.name: "Cambiar o guardar chat"
                    enabled: !window.busy && !window.approvalToken
                    onClicked: chatsDialog.open()
                }
            }
        }

        ColumnLayout {
            visible: messages.count === 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            Item { Layout.fillHeight: true }
            Label {
                id: emptyChatLabel
                Layout.fillWidth: true
                text: savedId ? "Este chat está vacío" : "¿En qué trabajamos hoy?"
                color: theme.muted
                horizontalAlignment: Text.AlignHCenter
                font.pixelSize: 20
            }
            Label {
                visible: !!savedId
                Layout.fillWidth: true
                text: "Envía un mensaje para empezar."
                color: theme.muted
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
            }
            Button {
                id: recoverTemporaryButton
                visible: !!savedId && !!window.views[window.temporaryId]?.rows.length
                enabled: !window.busy
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 8
                text: "Volver a los mensajes del temporal"
                onClicked: window.switchChat("", "", [], false)
            }
            Item { Layout.fillHeight: true }
        }

        ListView {
            id: history
            visible: messages.count > 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            // Give the bar its own space in the panel margin, outside selectable text.
            readonly property int barSpace: historyBar.width + 2
            Layout.rightMargin: -barSpace
            model: messages
            spacing: 10
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            function showLatest() {
                if (moving || historyBar.pressed) return
                positionViewAtEnd()
                settleEnd.restart()
            }
            // The last delegate can change height as its blocks wrap. Align once
            // after layout, not on every height change while reading older messages.
            FrameAnimation {
                id: settleEnd
                onTriggered: {
                    stop()
                    if (!history.moving && !historyBar.pressed) history.positionViewAtEnd()
                }
            }
            ScrollBar.vertical: ScrollBar {
                id: historyBar
                Accessible.name: "Desplazar historial del chat"
                policy: history.contentHeight > history.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                interactive: true
                hoverEnabled: true
                width: 14
                padding: 3
                minimumSize: Math.min(1, 30 / Math.max(1, height))
                background: Rectangle {
                    color: theme.surfaceRaised
                    radius: width / 2
                }
                contentItem: Rectangle {
                    color: historyBar.hovered || historyBar.pressed ? theme.accent : theme.muted
                    radius: width / 2
                }
            }
            delegate: Rectangle {
                id: messageRow
                required property string author
                required property string body
                required property bool pending
                required property bool error
                required property bool edited
                required property int index
                width: history.width - history.barSpace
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
                            text: messageRow.author + (messageRow.pending
                                ? (window.approvalKind === "search" ? " · buscando en internet · " : " · esperando respuesta · ") + window.waitingSeconds + " s"
                                : messageRow.error ? " · error" : messageRow.edited ? " · editado" : "")
                            color: messageRow.pending ? theme.muted : (messageRow.error ? theme.danger : theme.accent)
                            font.bold: true
                            Layout.fillWidth: true
                        }
                        Button {
                            visible: messageRow.author === "Tú" && !messageRow.pending
                            enabled: !window.busy && !window.approvalToken
                            text: "Editar"
                            Accessible.name: "Editar mensaje enviado"
                            onClicked: window.editMessage(messageRow.index)
                        }
                        CopyButton {
                            visible: messageRow.author === "Kore" && !messageRow.pending && !messageRow.error
                            value: messageRow.body
                            caption: messageBody.hasBlocks ? "Copiar todo" : "Copiar"
                            Accessible.name: "Copiar respuesta completa de Kore"
                        }
                    }
                    MessageBody {
                        id: messageBody
                        width: parent.width
                        sourceText: messageRow.body
                        sender: messageRow.author
                        colors: theme
                        onSourceRequested: function(address) {
                            sourceDialog.address = address
                            sourceDialog.open()
                        }
                    }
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
                    onTextChanged: window.dictatedDraft = ""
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
                    Button {
                        id: latestButton
                        visible: history.visible && historyBar.visible && !history.atYEnd
                        text: window.width < 400 ? "↓" : "↓ Al final"
                        Layout.preferredWidth: window.width < 400 ? 36 : implicitWidth
                        Accessible.name: "Ir al final del chat"
                        onClicked: {
                            history.cancelFlick()
                            history.showLatest()
                        }
                    }
                    Item { Layout.fillWidth: true }
                    Button {
                        id: manualMicButton
                        visible: !window.useMock
                        enabled: !window.busy && !window.approvalToken && !voice.paused
                        Layout.preferredWidth: 42
                        text: voice.manualPending ? "…" : voice.mode === "dictate" ? "■" : "🎙"
                        Accessible.name: voice.manualPending || voice.mode === "dictate"
                            ? "Cancelar dictado manual"
                            : "Dictar mensaje por micrófono sin decir Oye Kore"
                        ToolTip.visible: hovered
                        ToolTip.text: voice.manualPending || voice.mode === "dictate"
                            ? "Cancelar el dictado y volver a la escucha de activación."
                            : "Dictar sin «Oye Kore». " + window.dictationPrivacy
                        onClicked: voice.toggleManualDictation()
                    }
                    Button {
                        id: webButton
                        visible: !window.useMock
                        enabled: !window.busy && !window.approvalToken
                        Layout.preferredWidth: 56
                        text: "Web"
                        Accessible.name: "Buscar en internet con autorización"
                        ToolTip.visible: hovered
                        ToolTip.text: "Preparar una búsqueda en internet (/web)"
                        onClicked: {
                            if (!/^\s*\/web(?:\s|$)/i.test(composer.text))
                                composer.insert(0, "/web ")
                            composer.forceActiveFocus()
                            composer.cursorPosition = composer.length
                        }
                    }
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
        id: chatsDialog
        property var items: []
        property string failure: ""
        property string openingId: ""
        property int savingTurns: 0
        readonly property int messageCount: {
            if (!visible || window.savedId) return 0
            let count = 0
            for (let i = 0; i < messages.count; ++i)
                if (messages.get(i).author === "Kore") count += 2
            return count
        }
        readonly property bool includeHistory: messageCount > 0 && includeMessages.checked
        title: "Chats"
        modal: true
        anchors.centerIn: parent
        width: Math.min(400, window.width - 24)
        height: Math.min(380 + 56 * Math.min(3, items.length), window.height - 32)
        palette.window: theme.surface
        palette.windowText: theme.text
        closePolicy: window.busy ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: {
            chatName.clear()
            items = []
            failure = ""
            includeMessages.checked = true
            savingTurns = 0
            openingId = ""
            transport().chats({action: "list"})
        }
        contentItem: ColumnLayout {
            spacing: 8
            enabled: !window.busy
            Button {
                id: temporaryButton
                Layout.fillWidth: true
                visible: !!savedId
                text: "Volver al chat temporal"
                onClicked: switchChat("", "", [], false)
            }
            Label {
                Layout.fillWidth: true
                text: chatsDialog.messageCount
                    ? "Guarda el chat temporal antes de ocultar el panel. Solo se incluyen los mensajes con respuesta."
                    : "El chat temporal se descarta al ocultar el panel."
                visible: !savedId
                wrapMode: Text.Wrap
                color: theme.muted
            }
            TextField {
                id: chatName
                Layout.fillWidth: true
                maximumLength: 80
                placeholderText: chatsDialog.includeHistory ? "Nombre para esta conversación" : "Nombre del chat nuevo"
                Accessible.name: placeholderText
                onAccepted: window.createChat()
            }
            CheckBox {
                id: includeMessages
                visible: chatsDialog.messageCount > 0
                checked: true
                text: "Incluir los " + chatsDialog.messageCount + " mensajes del temporal"
                palette.windowText: theme.text
                palette.text: theme.text
            }
            Button {
                id: saveChatButton
                Layout.fillWidth: true
                text: chatsDialog.includeHistory ? "Guardar conversación" : "Crear chat vacío"
                enabled: chatName.text.trim() !== ""
                onClicked: window.createChat()
            }
            Label {
                text: "Guardados"
                font.bold: true
                color: theme.accent
                Layout.topMargin: 6
            }
            Label {
                visible: chatsDialog.failure !== "" || !chatsDialog.items.length
                Layout.fillWidth: true
                text: chatsDialog.failure || (window.busy ? "Cargando…" : "Todavía no tienes chats guardados.")
                textFormat: Text.PlainText
                color: chatsDialog.failure ? theme.danger : theme.muted
                wrapMode: Text.Wrap
            }
            ListView {
                id: chatList
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 6
                model: chatsDialog.items
                ScrollBar.vertical: ScrollBar {}
                delegate: RowLayout {
                    id: chatRow
                    required property var modelData
                    readonly property bool activeChat: modelData.chat_id === window.savedId
                    readonly property string countText: modelData.message_count === 0
                        ? "Sin mensajes" : modelData.message_count + " mensajes"
                    width: chatList.width - 10
                    Button {
                        id: openChatButton
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: chatRow.modelData.title
                        Accessible.name: "Abrir " + text + ", " + chatRow.countText
                        background: Rectangle {
                            radius: 5
                            color: openChatButton.hovered ? theme.background : theme.surfaceRaised
                            border.color: openChatButton.activeFocus ? theme.accent : "transparent"
                        }
                        contentItem: RowLayout {
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Label {
                                    Layout.fillWidth: true
                                    text: openChatButton.text
                                    textFormat: Text.PlainText
                                    color: theme.text
                                    elide: Text.ElideRight
                                    ToolTip.visible: truncated && openChatButton.hovered
                                    ToolTip.text: text.replace(/&/g, "&amp;").replace(/</g, "&lt;")
                                }
                                Label {
                                    text: chatRow.countText
                                    color: theme.muted
                                    font.pixelSize: 12
                                }
                            }
                            Label {
                                text: chatsDialog.openingId === chatRow.modelData.chat_id
                                    ? "Abriendo…" : chatRow.activeChat ? "Actual" : "Abrir ›"
                                color: theme.accent
                            }
                        }
                        onClicked: {
                            chatsDialog.failure = ""
                            chatsDialog.openingId = chatRow.modelData.chat_id
                            window.transport().chats({action: "open", chat_id: chatRow.modelData.chat_id})
                        }
                    }
                    Button {
                        text: "Eliminar"
                        Accessible.name: "Eliminar " + modelData.title
                        onClicked: {
                            deleteDialog.chat = modelData
                            deleteDialog.open()
                        }
                    }
                }
            }
            Button {
                Layout.alignment: Qt.AlignRight
                text: "Cerrar"
                onClicked: chatsDialog.close()
            }
        }
    }

    Dialog {
        id: deleteDialog
        property var chat: ({})
        anchors.centerIn: parent
        title: "Eliminar chat"
        modal: true
        width: Math.min(360, window.width - 24)
        palette.window: theme.surface
        palette.windowText: theme.text
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Eliminar"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
        }
        contentItem: Label {
            text: "¿Eliminar «" + (deleteDialog.chat.title || "") + "» y todos sus mensajes? No se puede deshacer."
            textFormat: Text.PlainText
            color: theme.text
            wrapMode: Text.Wrap
        }
        onAccepted: transport().chats({action: "delete", chat_id: chat.chat_id})
    }

    Dialog {
        id: settingsDialog
        palette.window: theme.surface
        palette.windowText: theme.text
        title: "Configuración"
        modal: true
        anchors.centerIn: parent
        width: Math.min(400, window.width - 24)
        height: Math.min(570, window.height - 24)
        standardButtons: Dialog.Cancel | Dialog.Ok
        readonly property bool editingVoice: settingsTabs.currentIndex === 1
        property bool loaded: false
        onOpened: {
            loaded = false
            settingsTabs.currentIndex = 0
            advancedOnly.checked = false
            standardButton(Dialog.Ok).text = Qt.binding(() => editingVoice ? "Guardar voz" : "Guardar chat")
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Ok).enabled = Qt.binding(function() {
                if (!loaded || modelsLoading || window.busy) return false
                if (editingVoice) return audioForm.valid
                return modelBox.editText.trim() !== "" && !(advancedOnly.checked && keyField.localProvider)
            })
            keyField.clear()
            audioForm.apiKey = ""
            transport().settings()
        }
        onRejected: { keyField.clear(); audioForm.apiKey = "" }
        onAccepted: {
            savingSettings = true
            if (editingVoice) {
                transport().saveSpeech(audioForm.mode, audioForm.modelName.trim(),
                    audioForm.endpoint.trim(), audioForm.apiKey.trim())
            } else {
                transport().saveSettings(providerBox.currentText, modelBox.editText.trim(),
                    endpointField.text.trim(), keyField.valueForRequest, advancedOnly.checked, correctDictation.checked)
            }
            keyField.clear()
            audioForm.apiKey = ""
        }
        contentItem: ColumnLayout {
            spacing: 8
            TabBar {
                id: settingsTabs
                Layout.fillWidth: true
                enabled: settingsDialog.loaded && !modelsLoading
                TabButton { text: "Chat y tareas" }
                TabButton { text: "Voz y audio" }
                onCurrentIndexChanged: if (settingsScroll?.contentItem) settingsScroll.contentItem.contentY = 0
            }
            ScrollView {
                id: settingsScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                contentHeight: settingsDialog.editingVoice ? audioForm.implicitHeight : chatForm.implicitHeight
                clip: true
                enabled: settingsDialog.loaded && !modelsLoading
                ColumnLayout {
                    id: chatForm
                    width: settingsScroll.availableWidth
                    spacing: 6
                    visible: !settingsDialog.editingVoice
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
                        onEditTextChanged: if (keyField && correctDictation) { keyField.text = ""; correctDictation.checked = false }
                    }
                    Button { text: modelsLoading ? "Consultando…" : "Detectar modelos"; onClicked: refreshModels() }
                    Label { text: "Dirección del servicio"; color: theme.text }
                    TextField { id: endpointField; Layout.fillWidth: true; placeholderText: "Endpoint"; onTextEdited: { keyField.text = ""; correctDictation.checked = false } }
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
                    CheckBox {
                        id: correctDictation
                        visible: !window.useMock && !advancedOnly.checked && !keyField.localProvider
                        text: "Corregir texto de Vosk con la API"
                        Accessible.description: "Enviará el texto antes de pulsar Enviar. No incluye audio ni historial."
                        ToolTip.visible: hovered
                        ToolTip.text: Accessible.description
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
                }
                SpeechSettingsForm {
                    id: audioForm
                    width: settingsScroll.availableWidth
                    visible: settingsDialog.editingVoice
                    colors: theme
                    simulated: window.useMock
                    saved: window.speechSettings
                }
            }
            Label {
                Layout.fillWidth: true
                visible: errorMessage !== ""
                text: errorMessage
                textFormat: Text.PlainText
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
            const failedLast = first === messages.count - 1 && messages.get(first).error
            if (failedLast && pendingResumeAfter !== null) previous = pendingResumeAfter
            row = -1
            editField.clear()
            if (!savedId || failedLast) messages.remove(first, messages.count - first)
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
            text: savedId ? "Se borrarán los mensajes de este chat guardado, pero conservarás su nombre. ¿Continuar?"
                          : "Se eliminarán los mensajes del chat temporal. ¿Continuar?"
            color: theme.text
            wrapMode: Text.WordWrap
            padding: 18
        }
        onAccepted: transport().clear(sessionId)
    }


    Dialog {
        id: sourceDialog
        property string address: ""
        title: "Abrir fuente en el navegador"
        anchors.centerIn: parent
        modal: true
        width: Math.min(400, window.width - 24)
        height: Math.min(310, window.height - 36)
        palette.window: theme.surface
        palette.windowText: theme.text
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = "Abrir"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
        }
        contentItem: ScrollView {
            contentWidth: availableWidth
            clip: true
            TextArea {
                text: sourceDialog.address
                textFormat: TextEdit.PlainText
                readOnly: true
                selectByMouse: true
                color: theme.text
                background: Rectangle { color: theme.background }
                wrapMode: TextEdit.Wrap
            }
        }
        onAccepted: {
            if (/^https?:\/\/[^\s<>"\\]+$/i.test(address) && !Qt.openUrlExternally(address))
                window.errorMessage = "No se pudo abrir la fuente en el navegador."
        }
    }

    Dialog {
        id: approvalDialog
        palette.window: theme.surface
        palette.windowText: theme.text
        anchors.centerIn: parent
        readonly property bool applying: window.approvalKind === "apply"
        readonly property bool launching: window.approvalKind === "launch"
        readonly property bool desktop: window.approvalKind === "desktop"
        readonly property bool routine: window.approvalKind === "routine"
        readonly property bool searching: window.approvalKind === "search"
        title: routine ? "Permiso persistente" : desktop ? "Confirmar cambio de escritorio"
            : searching ? "Autorizar búsqueda web" : launching ? "Confirmar apertura"
            : applying ? "Revisar cambio en el sistema" : "Autorizar uso de API"
        modal: true
        closePolicy: searching ? Popup.CloseOnEscape : (Popup.CloseOnEscape | Popup.CloseOnPressOutside)
        width: Math.min(400, window.width - 24)
        height: Math.min((launching ? 350 : 500) + (voice.listening ? 60 : 0), window.height - 36)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = routine ? "Confirmar permiso" : desktop ? "Aplicar"
                : searching ? "Buscar en internet" : launching ? "Abrir" : applying ? "Aplicar cambio" : "Enviar a la API"
            standardButton(Dialog.Cancel).text = "Cancelar"
            if (searching) reviewText.forceActiveFocus()
            else standardButton(Dialog.Cancel).forceActiveFocus()
            reviewScroll.contentItem.contentY = 0
        }
        Shortcut {
            sequences: ["Ctrl+Return", "Ctrl+Enter"]
            enabled: approvalDialog.opened && approvalDialog.searching && !window.busy
            autoRepeat: false
            onActivated: approvalDialog.accept()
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
                    id: reviewText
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
                text: approvalDialog.searching ? "Pulsa Buscar en internet o Ctrl+Enter para autorizar solo esta consulta. No se abrirán enlaces ni se ejecutarán acciones en tu equipo."
                    : approvalDialog.routine ? "Solo puedes cambiar permisos persistentes con los botones del panel."
                    : approvalDialog.desktop ? "Permiso de una sola vez. Revisa los pasos; no se modifica la configuración de Hyprland."
                    : approvalDialog.launching ? "Permiso de una sola vez. La apertura se resuelve localmente."
                    : approvalDialog.applying ? "Autorizas solo esta operación. No se enviarán más datos a la API."
                                              : "Enviar no autoriza cambios en tu equipo."
                color: theme.muted
                wrapMode: Text.Wrap
            }
            RowLayout {
                visible: voice.listening && !approvalDialog.routine
                Layout.fillWidth: true
                Label {
                    Layout.fillWidth: true
                    text: !window.active ? "Enfoca Kore para decidir por voz."
                        : voice.ready && voice.reviewing && voice.phrase
                        ? "Di «" + voice.phrase + "» o «rechazo»." : "Preparando voz…"
                    color: theme.accent
                    wrapMode: Text.Wrap
                }
                Button { text: "Apagar mic."; onClicked: voice.listening = false }
            }
        }
        onAccepted: window.decideApproval(window.approvalKind)
        onRejected: window.decideApproval("cancel")
    }
}
