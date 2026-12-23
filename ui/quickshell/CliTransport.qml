import QtQuick
import Quickshell
import Quickshell.Io

Item {
    signal healthFinished(bool available, string provider)
    signal chatFinished(string sessionId, string requestId, string reply, string provider)
    signal chatFailed(string requestId, string message)
    signal operationFailed(string operation, string requestId, string message)
    signal clearFinished(string sessionId)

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
                    else if (operation === "chat") chatFinished(data.session_id, data.request_id, data.reply, data.provider)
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
    function chat(sessionId, requestId, message) {
        call("chat", {session_id: sessionId, request_id: requestId, message: message})
    }
    function clear(sessionId) { call("clear", {session_id: sessionId}) }
}

