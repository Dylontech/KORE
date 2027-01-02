import QtQuick
import Quickshell
import Quickshell.Io

Item {
    id: bridge
    signal healthFinished(bool available, string provider)
    signal chatFinished(string sessionId, string requestId, string reply, string provider, var speakVolume, var memories, var consulted, string emotion)
    signal chatProgress(string sessionId, string requestId, var data)  // The answer while it is written.
    signal speechSaved(var speech)
    signal chatFailed(string requestId, string message)
    signal approvalRequired(string sessionId, string requestId, string reason, string scope, string kind, string token, string image, bool lasting)
    signal operationFailed(string operation, string requestId, string message)
    signal clearFinished(string sessionId)
    signal chatsFinished(var data)
    signal memoriesFinished(var data)
    signal tasksFinished(var data)
    signal modesFinished(var data)
    signal settingsFinished(string provider, string model, string endpoint, bool apiKeySet, var advanced, var speech)
    signal stopFinished(string requestId, bool stopped)
    signal permissionsFinished(bool sudoOnly, var tools, bool saved)
    signal mailFinished(var mail, bool saved)
    signal whatsappFinished(var whatsapp, bool saved, string warning)
    signal initiativeFinished(var initiative, bool saved)
    signal personalityFinished(var personality, bool saved)
    signal questionAsked(string sessionId, string requestId, var question)
    signal modelsFinished(string provider, var models)

    property string pendingSessionId: ""
    property string pendingRequestId: ""
    property string operation: ""
    property bool responseReceived: false
    property string inputLine: ""
    property var queued: null  // A WhatsApp change that waits for the status poll to end.
    readonly property bool polling: operation === "whatsapp" && !queued
    readonly property bool busy: operation !== "" || process.running || queued !== null

    function flush() {
        if (!queued || operation || process.running) return
        const payload = queued
        queued = null
        call("save-whatsapp", payload)
    }

    function fail(message) {
        if (responseReceived || !operation) return
        responseReceived = true
        operationFailed(operation, pendingRequestId, message)
    }

    Timer {
        id: deadline
        onTriggered: {
            bridge.fail(interval === 3000 ? "No se pudo iniciar korectl. Revisa el entorno de Kore."
                                   : "Se agotó el tiempo de espera. Inténtalo de nuevo.")
            bridge.inputLine = ""
            process.running = false
            bridge.operation = ""
            Qt.callLater(bridge.flush)
        }
    }

    Process {
        id: process
        command: ["korectl", bridge.operation]
        stdinEnabled: true
        onStarted: {
            // Allow korectl's 305 s chat deadline to report the underlying error first.
            deadline.interval = bridge.operation === "chat" ? 307000 : 67000
            deadline.restart()
            if (bridge.inputLine) write(bridge.inputLine)
            bridge.inputLine = ""
        }
        stdout: SplitParser {
            onRead: function(line) {
                if (bridge.responseReceived || !bridge.operation) return
                let data
                try {
                    data = JSON.parse(line)
                } catch (error) {
                    bridge.fail("El puente devolvió JSON inválido.")
                    return
                }
                if (bridge.operation === "chat" && typeof data?.event === "string") {
                    bridge.chatProgress(bridge.pendingSessionId, bridge.pendingRequestId, data)
                    return
                }
                if (!data || typeof data.ok !== "boolean") {
                    bridge.fail("Respuesta incompatible de korectl.")
                    return
                }
                if (data.ok && ((bridge.operation === "health" && data.api_version !== 1)
                    || (bridge.pendingSessionId && data.session_id !== bridge.pendingSessionId)
                    || (bridge.operation === "chat" && (data.request_id !== bridge.pendingRequestId || typeof data.reply !== "string"))
                    || (bridge.operation === "clear" && data.cleared !== true))) {
                    bridge.fail("La respuesta no corresponde a la solicitud.")
                    return
                }
                bridge.responseReceived = true
                if (data.ok === true) {
                    if (bridge.operation === "settings") {
                        bridge.permissionsFinished(data.sudo_only === true, data.tools || {}, false)
                        bridge.mailFinished(data.mail || {}, false)
                        bridge.initiativeFinished(data.initiative || {}, false)
                        bridge.personalityFinished(data.personality || {}, false)
                        bridge.whatsappFinished(data.whatsapp || {}, false, "")
                    }
                    if (bridge.operation === "health") bridge.healthFinished(true, data.provider)
                    else if (bridge.operation === "save-stt") bridge.speechSaved(data.speech)
                    else if (bridge.operation === "save-mail") bridge.mailFinished(data.mail || {}, true)
                    else if (bridge.operation === "whatsapp" || bridge.operation === "save-whatsapp")
                        bridge.whatsappFinished(data.whatsapp || {}, bridge.operation === "save-whatsapp", data.warning || "")
                    else if (bridge.operation === "save-initiative") bridge.initiativeFinished(data.initiative || {}, true)
                    else if (bridge.operation === "save-personality") bridge.personalityFinished(data.personality || {}, true)
                    else if (bridge.operation === "save-permissions") bridge.permissionsFinished(data.sudo_only === true, data.tools || {}, true)
                    else if (bridge.operation === "settings" || bridge.operation === "save-settings") bridge.settingsFinished(data.provider, data.model || "", data.endpoint || "", data.api_key_set === true, {
                        provider: data.advanced_provider || "", model: data.advanced_model || "",
                        endpoint: data.advanced_endpoint || "", keySet: data.advanced_key_set === true
                    }, data.speech || {})
                    else if (bridge.operation === "models") bridge.modelsFinished(data.provider, data.models || [])
                    else if (bridge.operation === "chats") bridge.chatsFinished(data)
                    else if (bridge.operation === "memories") bridge.memoriesFinished(data)
                    else if (bridge.operation === "tasks") bridge.tasksFinished(data)
                    else if (bridge.operation === "modes") bridge.modesFinished(data)
                    else if (bridge.operation === "chat") {
                        if (data.requires_approval === true) {
                            if (!["apply", "launch", "desktop", "routine", "command", "message", "agent", "reminder", "search", "view"].includes(data.approval_kind) || !data.approval_id || !data.approval_scope) {
                                bridge.operationFailed("chat", data.request_id, "Solicitud de autorización incompleta. Actualiza kored.")
                                return
                            }
                            bridge.approvalRequired(data.session_id, data.request_id, data.approval_reason || data.reply,
                                                    data.approval_scope, data.approval_kind, data.approval_id,
                                                    data.approval_image || "", data.approval_lasting === true)
                        } else {
                            bridge.chatFinished(data.session_id, data.request_id, data.reply, data.provider,
                                                data.speak_volume ?? null, data.memories || [], data.consulted || [], data.emotion || "neutral")
                            if (data.question?.id && Array.isArray(data.question.options))
                                bridge.questionAsked(data.session_id, data.request_id, data.question)
                        }
                    }
                    else bridge.clearFinished(data.session_id)
                } else {
                    bridge.operationFailed(bridge.operation, bridge.pendingRequestId, data.error?.message || "Error del servicio.")
                }
            }
        }
        onExited: function(exitCode, _exitStatus) {
            deadline.stop()
            bridge.fail("korectl terminó sin respuesta (código " + exitCode + ").")
            bridge.inputLine = ""
            bridge.operation = ""
            Qt.callLater(bridge.flush)
        }
    }

    // Apart from the other process, which is still waiting for the answer to stop.
    Process {
        id: stopper
        property string requestId: ""
        property string line: ""
        property bool stopped: false
        command: ["korectl", "stop"]
        stdinEnabled: true
        onStarted: write(line)
        stdout: SplitParser {
            onRead: function(line) {
                try { stopper.stopped = JSON.parse(line).stopped === true } catch (error) {}
            }
        }
        onExited: bridge.stopFinished(requestId, stopped)
    }
    function stop(sessionId, requestId) {
        if (stopper.running) return
        stopper.requestId = requestId
        stopper.stopped = false
        stopper.line = JSON.stringify({session_id: sessionId, request_id: requestId}) + "\n"
        stopper.running = true
    }

    function call(name, payload) {
        if (busy) {
            operationFailed(name, payload?.request_id || "", "Espera a que termine la operación actual.")
            return
        }
        operation = name
        responseReceived = false
        pendingSessionId = payload?.session_id || ""
        pendingRequestId = payload?.request_id || ""
        inputLine = payload ? JSON.stringify(payload) + "\n" : ""
        deadline.interval = 3000
        deadline.restart()
        process.running = true
    }

    function health() { call("health", null) }
    function chat(sessionId, requestId, message, decision, token, resumeAfter, source, answer) {
        if (typeof decision === "boolean" || (decision && !token)) {
            operationFailed("chat", requestId, "El panel y el puente tienen versiones distintas. Reinicia el panel de Kore.")
            return
        }
        const payload = {session_id: sessionId, request_id: requestId, message: message,
                         source: source || "text", decision: decision || null, approval_id: token || null, stream: true}
        payload.desktop_session = desktopSession()
        if (typeof resumeAfter === "string") payload.resume_after = resumeAfter
        if (answer) {
            payload.question_id = answer.question
            payload.answer = answer.option
        }
        call("chat", payload)
    }
    function desktopSession() {
        const keys = ["WAYLAND_DISPLAY", "DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR",
                      "XDG_SESSION_ID", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP",
                      "XDG_SESSION_DESKTOP", "HYPRLAND_INSTANCE_SIGNATURE",
                      "DBUS_SESSION_BUS_ADDRESS", "XDG_DATA_DIRS", "XDG_CONFIG_DIRS",
                      "XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"]
        const session = {}
        for (const key of keys) {
            const value = Quickshell.env(key)
            if (value && value.length <= 2048) session[key] = value
        }
        return session
    }
    function clear(sessionId) { call("clear", {session_id: sessionId}) }
    function chats(payload) { call("chats", payload) }
    function memories(payload) { call("memories", payload) }
    function tasks(payload) { call("tasks", payload) }
    function modes(payload) { call("modes", payload) }
    function settings() { call("settings", null) }
    function saveSpeech(model, endpoint, apiKey, output) {
        call("save-stt", {model, endpoint, api_key: apiKey, output})
    }
    function saveMail(address, password, notify) { call("save-mail", {address, password, notify}) }
    function disconnectMail() { call("save-mail", {disconnect: true}) }
    function whatsapp() { call("whatsapp", null) }
    function saveWhatsapp(action, notify, voice) {
        if (operation === "whatsapp") queued = {action, notify, voice}
        else call("save-whatsapp", {action, notify, voice})
    }
    function saveInitiative(values) { call("save-initiative", values) }
    function savePersonality(values) { call("save-personality", values) }
    function savePermissions(sudoOnly, tools) { call("save-permissions", {sudo_only: sudoOnly, tools}) }
    function saveSettings(provider, model, endpoint, apiKey, advancedOnly) {
        call("save-settings", {provider: provider, model: model, endpoint: endpoint, advanced_only: advancedOnly === true, api_key: apiKey === "" ? null : apiKey})
    }
    function models(provider, model, endpoint, apiKey) {
        call("models", {provider: provider, model: model === "" ? null : model, endpoint: endpoint === "" ? null : endpoint, api_key: apiKey === "" ? null : apiKey})
    }
}

