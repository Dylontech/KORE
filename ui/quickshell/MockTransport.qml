import QtQuick

QtObject {
    signal healthFinished(bool available, string provider, bool voiceCorrection)
    signal speechSaved(var speech)
    signal chatFinished(string sessionId, string requestId, string reply, string provider)
    signal chatFailed(string requestId, string message)
    signal approvalRequired(string sessionId, string requestId, string reason, string scope, string kind, string token)
    signal operationFailed(string operation, string requestId, string message)
    signal clearFinished(string sessionId)
    signal chatsFinished(var data)
    signal settingsFinished(string provider, string model, string endpoint, bool apiKeySet, var advanced, bool voiceCorrection, var speech)
    signal modelsFinished(string provider, var models)

    function health() {
        healthFinished(true, "fake", false)
    }

    property var library: ({})

    function chats(payload) {
        const action = payload.action
        if (action === "dismiss") return
        if (action === "list") {
            const chats = Object.values(library).map(chat => ({
                chat_id: chat.chat_id, title: chat.title, message_count: chat.entries.length * 2
            }))
            chatsFinished({action, chats})
            return
        }
        let id = payload.chat_id
        if (action === "delete") {
            delete library[id]
            chatsFinished({action, chat_id: id})
            return
        }
        if (action === "create") {
            id = "saved-" + Date.now()
            library[id] = {chat_id: id, title: payload.title, entries: payload.entries || []}
        }
        chatsFinished({action, chat_id: id, title: library[id].title, entries: library[id].entries})
    }

    function chat(sessionId, requestId, message, decision, token, resumeAfter, source) {
        const reply = message === "Hola, Kore"
            ? "¡Hola! ¿En qué trabajamos hoy?"
            : "Prueba local: " + message
        const saved = library[sessionId]
        if (saved) {
            const edited = typeof resumeAfter === "string"
            if (edited) saved.entries.length = saved.entries.findIndex(e => e.turn_id === resumeAfter) + 1
            saved.entries.push({turn_id: requestId, question: message, answer: reply, edited})
        }
        chatFinished(sessionId, requestId, reply, "fake")
    }

    function clear(sessionId) {
        if (library[sessionId]) library[sessionId].entries = []
        clearFinished(sessionId)
    }

    property var speechSettings: ({mode: "local"})
    function settings() { settingsFinished("fake", "fake", "", false, {}, false, speechSettings) }
    function saveSpeech(mode, model, endpoint, apiKey) {
        speechSettings = {mode, model, endpoint, api_key_set: false}
        speechSaved(speechSettings)
    }
    function saveSettings(provider, model, endpoint, apiKey, advancedOnly, voiceCorrection) { settingsFinished(provider, model, endpoint, apiKey !== "", {}, false, speechSettings) }
    function models(provider, model, endpoint, apiKey) { modelsFinished(provider, provider === "fake" ? ["fake"] : []) }
}

