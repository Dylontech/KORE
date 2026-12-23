import QtQuick
import Quickshell
import Quickshell.Io

Item {
    signal healthFinished(bool available, string provider)
    signal chatFinished(string sessionId, string requestId, string reply, string provider)
    signal chatFailed(string requestId, string message)
    signal approvalRequired(string sessionId, string requestId, string reason, string scope)
    signal operationFailed(string operation, string requestId, string message)
    signal clearFinished(string sessionId)
    signal settingsFinished(string provider, string model, string endpoint, bool apiKeySet)

    property string pendingSessionId: ""
    property string pendingRequestId: ""
    property string operation: ""

    Process {
        id: process
        command: ["korectl", operation]
        stdinEnabled: true
        stdout: SplitParser {
            onRead: function(line) {
                let data
                try {
                    data = JSON.parse(line)
                } catch (error) {
                    operationFailed(operation, pendingRequestId, "El puente devolvió JSON inválido.")
                    return
                }
                if (data.ok === true) {
                    if (operation === "health") healthFinished(true, data.provider)
                    else if (operation === "settings" || operation === "save-settings") settingsFinished(data.provider, data.model || "", data.endpoint || "", data.api_key_set === true)
                    else if (operation === "chat") {
                        if (data.requires_approval === true)
                            approvalRequired(data.session_id, data.request_id, data.approval_reason || data.reply, data.approval_scope || "")
                        else
                            chatFinished(data.session_id, data.request_id, data.reply, data.provider)
                    }
                    else clearFinished(data.session_id)
                } else {
                    operationFailed(operation, data.request_id || pendingRequestId, data.error?.message || "Error del servicio.")
                }
            }
        }
        onExited: function(exitCode, _exitStatus) {
            if (exitCode !== 0) operationFailed(operation, pendingRequestId, "korectl terminó con código " + exitCode + ".")
            operation = ""
        }
    }

    function call(name, payload) {
        operation = name
        pendingSessionId = payload?.session_id || ""
        pendingRequestId = payload?.request_id || ""
        if (process.running) process.running = false
        Qt.callLater(function() {
            process.running = true
            if (payload) process.write(JSON.stringify(payload) + "\n")
        })
    }

    function health() { call("health", null) }
    function chat(sessionId, requestId, message, externalApproved) {
        call("chat", {session_id: sessionId, request_id: requestId, message: message, external_approved: externalApproved === true})
    }
    function clear(sessionId) { call("clear", {session_id: sessionId}) }
    function settings() { call("settings", null) }
    function saveSettings(provider, model, endpoint, apiKey) {
        call("save-settings", {provider: provider, model: model, endpoint: endpoint, api_key: apiKey === "" ? null : apiKey})
    }
}

