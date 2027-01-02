import QtQuick

QtObject {
    signal healthFinished(bool available, string provider)
    signal chatProgress(string sessionId, string requestId, var data)
    signal speechSaved(var speech)
    signal chatFinished(string sessionId, string requestId, string reply, string provider, var speakVolume, var memories, var consulted, string emotion)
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

    function health() {
        healthFinished(true, "fake")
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
        chatFinished(sessionId, requestId, reply, "fake", null, [], [], message === "Hola, Kore" ? "happy" : "neutral")
    }

    property var remembered: []
    property int lastMemory: 0
    property bool shareMemories: true
    function memories(payload) {
        const action = payload.action, now = Date.now() / 1000
        if (action === "add") {
            remembered = remembered.concat({id: ++lastMemory, text: payload.text, project: payload.project || "",
                                            source: "panel", created: now, updated: now})
        } else if (action === "edit") {
            remembered = remembered.map(item => item.id === payload.id
                ? Object.assign({}, item, {text: payload.text, project: payload.project, updated: now}) : item)
        } else if (action === "delete") remembered = remembered.filter(item => item.id !== payload.id)
        else if (action === "delete_project") remembered = remembered.filter(item => item.project !== payload.project)
        else if (action === "delete_all") remembered = []
        else if (action === "share") shareMemories = payload.share
        memoriesFinished({action, share: shareMemories, memories: remembered})
    }

    property var delegated: [
        {id: 2, goal: "Añadir pruebas al formulario", project: "Faro", state: "proposed", label: "Propuesta", report: "", started: false, command: "", trial: null},
        {id: 1, goal: "Corregir la suma", project: "Faro", state: "done", label: "Terminada", report: "Corregí suma.py.", started: true, command: "pytest -q", trial: null}]
    function tasks(payload) {
        const result = {action: payload.action, id: payload.id}
        if (payload.action === "review")
            result.review = {files: [{path: "suma.py", change: "cambiado"}], ignored: [], digest: "x",
                             diff: "--- a/suma.py\n+++ b/suma.py\n@@ -1,2 +1,2 @@\n def suma(a, b):\n-    return a - b\n+    return a + b"}
        else if (payload.action === "accept") {
            delegated = delegated.map(item => item.id === payload.id ? Object.assign({}, item, {state: "accepted", label: "Aceptada"}) : item)
            result.message = "Acepté la tarea " + payload.id + "."
        } else if (payload.action === "test") {
            const trial = {command: payload.command, state: "passed", summary: "Pasaron.", output: "1 passed in 0.01s", digest: "x"}
            delegated = delegated.map(item => item.id === payload.id ? Object.assign({}, item, {trial}) : item)
        } else if (payload.action === "remove") delegated = delegated.filter(item => item.id !== payload.id)
        result.tasks = delegated
        tasksFinished(result)
    }

    property var savedModes: [{name: "programador", steps: [
        {kind: "open", app: "code", workspace: 1, summary: "Abrir Visual Studio Code en el escritorio 1."},
        {kind: "close", apps: ["Steam"], every: true, summary: "Cerrar todas las ventanas de Steam."}]}]
    function modes(payload) {
        const result = {action: payload.action, active: "programador", apps: [{id: "code", label: "Visual Studio Code"}, {id: "steam", label: "Steam"}],
                        controls: [{operation: "volume_set", label: "Poner el volumen al … %", level: true},
                                   {operation: "game_on", label: "Activar el modo juego de end-4", level: false}]}
        if (payload.action === "save") {
            const saved = {name: payload.name, steps: payload.steps.map(step => Object.assign({summary: "Paso de prueba."}, step))}
            savedModes = savedModes.filter(item => item.name !== payload.replaces).concat([saved])
            result.message = "Modo guardado."
        } else if (payload.action === "remove") savedModes = savedModes.filter(item => item.name !== payload.name)
        result.modes = savedModes
        modesFinished(result)
    }

    property bool resting: false
    property var games: ["Faro del Norte", "Carrera Lunar", "Reino de Papel"].map((name, i) => ({
        id: "app:" + i, name, store: ["Steam", "Epic Games", "Linux"][i], cover: "", icon: ""
    }))
    function room(payload) {
        if (payload.resting !== undefined) resting = payload.resting
        const day = 86400, now = Date.now() / 1000
        return {ok: true, resting, games, routines: ["trabajo", "estudio"], modes: ["programador", "juego"], mode: "programador",
                reminders: [{id: 1, kind: "reminder", text: "Llamar a Ana", due: now + 3600, repeat: ""},
                            {id: 2, kind: "alarm", text: "", due: now + day, repeat: ""}],
                projects: [...new Set(remembered.map(item => item.project).filter(Boolean))],
                achievements: ["reminder", "routine", "chat"].concat(remembered.length ? ["memory"] : [])}
    }

    function clear(sessionId) {
        if (library[sessionId]) library[sessionId].entries = []
        clearFinished(sessionId)
    }

    property var speechSettings: ({})
    property bool sudoOnly: false
    property var tools: ({})
    property var mail: ({})
    function saveMail(address, _password, notify) {
        mail = {address, notify, rejected: false}
        mailFinished(mail, true)
    }
    function disconnectMail() {
        mail = {}
        mailFinished(mail, true)
    }
    property var whatsappState: ({})
    function whatsapp() { whatsappFinished(whatsappState, false, "") }
    function saveWhatsapp(action, notify, voice) {
        whatsappState = action === "unlink" ? {}
            : {state: "open", linked: true, name: "Simulación", detail: "Conectado (simulado).", notify, voice}
        whatsappFinished(whatsappState, true, "")
    }
    property var initiative: ({})
    function saveInitiative(values) {
        initiative = values
        initiativeFinished(values, true)
    }
    property var personality: ({})
    function savePersonality(values) {
        personality = values
        personalityFinished(values, true)
    }
    function stop(_sessionId, requestId) { stopFinished(requestId, false) }
    function savePermissions(value, sources) {
        sudoOnly = value
        tools = sources
        permissionsFinished(value, sources, true)
    }
    function settings() {
        permissionsFinished(sudoOnly, tools, false)
        mailFinished(mail, false)
        initiativeFinished(initiative, false)
        personalityFinished(personality, false)
        whatsappFinished(whatsappState, false, "")
        settingsFinished("fake", "fake", "", false, {}, speechSettings)
    }
    function saveSpeech(model, endpoint, apiKey, output) {
        speechSettings = {model, endpoint, api_key_set: false, output}
        speechSaved(speechSettings)
    }
    function saveSettings(provider, model, endpoint, apiKey, advancedOnly) { settingsFinished(provider, model, endpoint, apiKey !== "", {}, speechSettings) }
    function models(provider, model, endpoint, apiKey) { modelsFinished(provider, provider === "fake" ? ["fake"] : []) }
}

