import QtQuick

QtObject {
    signal healthFinished(bool available, string provider)
    signal chatFinished(string sessionId, string requestId, string reply, string provider)
    signal chatFailed(string requestId, string message)
    signal operationFailed(string operation, string requestId, string message)
    signal clearFinished(string sessionId)
    signal settingsFinished(string provider, string model, string endpoint, bool apiKeySet)

    function health() {
        healthFinished(true, "fake")
    }

    function chat(sessionId, requestId, message) {
        const reply = message === "Hola, Kore"
            ? "¡Hola! ¿En qué trabajamos hoy?"
            : "Prueba local: " + message
        chatFinished(sessionId, requestId, reply, "fake")
    }

    function clear(sessionId) {
        clearFinished(sessionId)
    }

    function settings() { settingsFinished("fake", "", "", false) }
    function saveSettings(provider, model, endpoint, apiKey) { settingsFinished(provider, model, endpoint, apiKey !== "") }
}

