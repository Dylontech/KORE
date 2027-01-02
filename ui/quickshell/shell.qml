import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io

Window {
    id: window
    visible: useMock || Quickshell.env("KORE_START_HIDDEN") !== "1"
    width: usualWidth
    height: 760
    minimumWidth: wide ? 840 : 360
    minimumHeight: 600
    color: theme.window
    palette {
        window: "#2f8069"  // Fusion derives field and checkbox outlines from this.
        windowText: theme.text
        base: theme.background
        alternateBase: theme.surface
        text: theme.text
        button: "#12302a"
        buttonText: theme.text
        brightText: theme.text
        highlight: theme.accent
        highlightedText: "#04110c"
        placeholderText: theme.muted
        toolTipBase: theme.dialog
        toolTipText: theme.text
        link: theme.accent
        light: "#1d463c"
        midlight: "#183b33"
        mid: "#1d463c"
        dark: "#04100c"
        shadow: "#020605"
    }
    title: "Kore · panel aislado"

    onClosing: function(close) {
        close.accepted = false
        window.dismiss()
    }
    onVisibleChanged: {
        shift = 0
        regrown = false
        lastWidth = usualWidth
        if (visible) {
            placement.restart()
            if (ready && !intro.interrupted) intro.play()
        } else {
            intro.skip()
            if (ready) resetPanel()
        }
    }

    IpcHandler {
        id: panelIpc
        target: "kore"
        function approvalProtocol(): string { return "apply-launch-desktop-routine-command-message-agent-v5" }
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
            if (window.visible) hide()
            else show()
        }
        function show() {
            window.visible = true
            window.requestActivate()
        }
        function hide() { window.dismiss() }
        // At login: Kore wakes up and says hello. It never interrupts something in progress.
        function greet(): string {
            show()
            return window.useMock ? "mock" : window.greet() ? "ok" : "busy"
        }
        // The microphone stays paused meanwhile, so Kore does not hear itself.
        function say(text: string, volume: real): string {
            if (window.useMock) return "mock"
            if (holding.running || replyPanel.playing || speaker.speaking || (voice.listening && voice.mode === "dictate")) return "busy"
            speaker.speak(text, volume)
            return "ok"
        }
        // A chat of WhatsApp to answer, unfolded beside Kore.
        function reply(token: string): string {
            if (window.useMock) return "mock"
            replyPanel.open(token)
            show()
            return "ok"
        }
        // The service talks with the user: this panel must not listen. It expires if the service dies.
        function hold(seconds: int): string {
            if (window.useMock) return "mock"
            if (seconds <= 0) { holding.stop(); return "ok" }
            if (!holding.running && (replyPanel.playing || speaker.speaking || voice.manualPending
                || (voice.listening && voice.mode === "dictate"))) return "busy"
            holding.interval = Math.min(seconds, 400) * 1000
            holding.restart()
            return "ok"
        }
    }

    Timer { id: holding }
    Process { id: hush; command: ["korectl", "hush"] }
    Theme { id: theme }
    MockTransport { id: mock }
    CliTransport { id: cli }
    SpeechOutput {
        id: speaker
        onFailed: function(reason) { window.errorMessage = reason }
    }
    VoiceInput {
        id: voice
        reviewing: !!window.approvalToken && !approvalDialog.buttonsOnly
            && approvalDialog.opened && window.visible && window.active
        paused: holding.running || replyPanel.playing || speaker.speaking || window.busy || (!!window.approvalToken && !reviewing)
            || window.dialogOpen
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
                errorMessage = ""
                copyNotice = "Dictado transcrito y enviado automáticamente."
                copyNoticeTimer.restart()
                submitMessage(text, null, "voice")
                return
            }
            const separator = composer.text.endsWith("\n") ? "" : "\n"
            composer.insert(composer.length, separator + text)
            composer.cursorPosition = composer.length
            composer.forceActiveFocus()
            errorMessage = ""
            copyNotice = "Dictado agregado al borrador; pulsa Enviar cuando esté listo."
            copyNoticeTimer.restart()
        }
        onDecision: function(approved) {
            if (!reviewing || window.busy) return
            if (approved) approvalDialog.accept()
            else approvalDialog.reject()
        }
        onFailureChanged: if (failure) window.visible = true
    }

    // The greeting at login: "asleep", then "greeting", then "" again. The text stays in the empty chat.
    property string greeting: ""
    property string greetingText: ""
    property var greetingSettings: null  // Until they arrive, Kore sleeps.
    property int greetingTries: 0
    property double greetedAt: 0
    readonly property bool dictating: voice.listening && voice.mode === "dictate"
    onDictatingChanged: if (dictating) endGreeting()
    function greet() {
        if (greeting || pending || approvalToken || messages.count || savedId || dialogOpen || dictating
            || holding.running || replyPanel.shown || speaker.speaking) return false
        greetingText = ""
        greetingSettings = null
        greetingTries = 0
        greeting = "asleep"
        greetingService.call("settings", null)
        return true
    }
    function greetingFor(hour, name) {
        const hello = hour >= 5 && hour < 12 ? "Buenos días" : hour >= 12 && hour < 19 ? "Buenas tardes" : "Buenas noches"
        return hello + (name ? ", " + name : "") + ". ¿Qué vamos a hacer hoy?"
    }
    function wakeUp() {
        greetingText = greetingFor(new Date().getHours(), greetingSettings.personality?.name || Quickshell.env("USER"))
        greetedAt = Date.now()
        greeting = "greeting"
        const output = greetingSettings.speech?.output
        if (output?.enabled) speaker.speak(greetingText, output.volume)
    }
    function endGreeting() {
        if (greeting === "greeting") speaker.stop()
        greeting = ""
    }
    Korectl {
        id: greetingService
        onFinished: (request, data) => {
            if (window.greeting !== "asleep") return
            if (data.ok) window.greetingSettings = data
            else if (++window.greetingTries < 10) greetingRetry.restart()  // The service may still be starting.
            else window.greetingSettings = {}
        }
    }
    Timer {
        id: greetingRetry
        interval: 1000
        onTriggered: if (window.greeting === "asleep") greetingService.call("settings", null)
    }
    Timer {
        interval: 1500
        running: window.greeting === "asleep" && !!window.greetingSettings && !!avatarStage.avatar && !intro.running
        onTriggered: window.wakeUp()
    }
    Timer {
        interval: 250
        repeat: true
        running: window.greeting === "greeting"
        onTriggered: if (Date.now() - window.greetedAt >= 4000 && !speaker.speaking) window.greeting = ""
    }

    // The chat on the left and Kore on the right, when the window is wide enough.
    readonly property bool wide: preferences.layout === "wide" && preferences.avatar !== "2d"
    property bool environment: false  // Full screen.
    readonly property int replyWidth: 400
    readonly property int usualWidth: (wide ? 840 : 420) + (replyPanel.shown ? replyWidth : 0)
    // What is left for Kore. In a window that cannot grow, the WhatsApp chat covers her instead.
    readonly property bool beside: replyPanel.shown && width >= replyWidth + 360
    readonly property real koreWidth: beside ? width - replyWidth : width
    readonly property bool split: (wide || environment) && koreWidth >= 720
    readonly property real chatWidth: split ? Math.min(560, koreWidth / 2) : koreWidth
    readonly property bool dialogOpen: settingsDialog.visible || chatsDialog.visible || memoryDialog.visible || tasksDialog.visible || modesDialog.visible
        || clearDialog.visible || sourceDialog.visible || editDialog.visible || deleteDialog.visible
    property string spot: "room"
    property bool spotOpen: false  // The card of that spot.
    property bool closetOpen: false
    property var roomInfo: ({reminders: [], routines: [], modes: [], mode: "", projects: [], achievements: [], resting: false})
    property string roomFailure: ""
    property string game: ""  // The one taken from the shelf.
    property bool startingGame: false
    readonly property bool typing: replyPanel.composer.activeFocus || composer.activeFocus && composer.text !== ""
    function goTo(name) {
        spot = name
        spotOpen = name !== "room"
        game = ""
        askRoom({})
    }
    function playGame(id) {
        if (startingGame) return
        startingGame = true
        askRoom({play: id})
    }
    function useSpot(name) {  // A click on the room.
        if (name === "door") environment = false
        else if (name === "lamp" && spot === "bed") askRoom({resting: !roomInfo.resting})
        else if (name.startsWith("game:") && spot === "shelf") {  // The first click takes it and the second one plays.
            const id = name.slice(5)
            spotOpen = true
            if (game === id) playGame(id)
            else game = id
        }
        else if (name.startsWith("outfit:") && spot === "closet") wear(name.slice(7))
        else if (name === "closet" && spot === "closet") closetOpen = !closetOpen
        else goTo(name === "lamp" || name === "clock" ? "bed" : name.startsWith("game:") ? "shelf" : name.startsWith("outfit:") ? "closet" : name)
    }
    function wear(id) {
        if (preferences.outfit === id) return
        preferences.outfit = id
        if (!useMock) preferencesFile.writeAdapter()
    }
    function askRoom(payload) {
        if (useMock) showRoom(payload, mock.room(payload))
        else roomService.call("room", payload)
    }
    function showRoom(request, data) {
        if (request.play) startingGame = false
        const valid = data.ok && Array.isArray(data.achievements)  // A kored without the room answers something else.
        roomFailure = valid ? "" : data.error?.message || "No se pudo leer la habitación. Reinicia kored si acabas de actualizar Kore."
        if (!valid) return
        if (data.resting && !roomInfo.resting) voice.listening = false
        roomInfo = data
        if (request.play && environment) {
            const name = data.games?.find(item => item.id === request.play)?.name ?? "el juego"
            environment = false  // A full screen window would cover the game. The chat stays.
            copyNotice = "Abriendo " + name + "."
            copyNoticeTimer.restart()
        }
    }
    Korectl { id: roomService; onFinished: (request, data) => window.showRoom(request.payload, data) }
    Korectl {
        id: screenService
        onFinished: (_request, data) => {
            if (data.ok) screenForm.programs = data.programs || []
            screenForm.failure = data.ok ? "" : data.error?.message || "No pude consultar los permisos de la pantalla."
        }
    }
    function askScreen(payload) { if (!useMock) screenService.call("screen", payload) }
    SystemClock { id: wallClock; precision: SystemClock.Minutes }
    Timer {  // The rest can end by itself.
        running: window.visible && window.roomInfo.resting
        interval: 60000
        repeat: true
        onTriggered: window.askRoom({})
    }
    onEnvironmentChanged: {
        spot = "room"
        spotOpen = false
        closetOpen = false
        game = ""
        if (environment) askRoom({})
        visibility = environment ? Window.FullScreen : Window.Windowed
        placement.restart()
    }
    property int lastWidth: 0
    property real shift: 0  // What Hyprland moved Kore by growing from the center.
    property bool regrown: false
    onUsualWidthChanged: {
        if (visible && !environment && lastWidth) shift += (usualWidth - lastWidth) / 2
        lastWidth = usualWidth
        regrown = false
        placement.restart()
    }
    // Hyprland grows a window from its center, which can leave the chat outside the screen, does not
    // shrink it, and keeps it maximized after full screen. This only touches this window.
    Timer {
        id: placement
        interval: 120  // The compositor needs to see the new size first.
        onTriggered: {
            if (!window.visible || window.environment) return
            // A window that was hidden comes back with its previous size.
            if (replyPanel.shown && !window.beside && !window.regrown) {
                window.regrown = true  // Only once: a tiled window keeps its size.
                window.shift += (window.usualWidth - window.width) / 2
                window.width = Qt.binding(() => window.usualWidth)
                restart()
                return
            }
            if (!Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE")) return
            placing.shift = window.shift
            window.shift = 0
            placing.running = true
        }
    }
    Process {
        id: placing
        property real shift: 0
        command: ["hyprctl", "eval", `for _, w in ipairs(hl.get_windows()) do
            if w.pid == ${Quickshell.processId} and w.title == "${window.title}" and w.floating then
                if w.fullscreen ~= 0 then
                    hl.dispatch(hl.dsp.window.fullscreen_state({ window = w, internal = 0, client = 0 }))
                elseif w.size.x ~= ${window.width} then
                    hl.dispatch(hl.dsp.window.resize({ window = w, x = ${window.width}, y = ${window.height} }))
                end
                local left, x = w.monitor.x + 12, w.at.x + ${shift}
                local right = w.monitor.x + w.monitor.width / w.monitor.scale - 12 - ${window.width}
                if ${shift} ~= 0 and x > right then x = right end
                if x < left then x = left end
                if x ~= w.at.x then hl.dispatch(hl.dsp.window.move({ window = w, x = x, y = w.at.y })) end
            end
        end`]
    }
    function dismiss() {
        const full = environment
        environment = false  // First, or it would come back in full screen.
        replyPanel.close()
        visible = false
        if (!full) return
        width = Qt.binding(() => usualWidth)  // The compositor had no time to restore it.
        height = 760
    }
    Shortcut {
        sequence: "Escape"
        enabled: (window.environment || replyPanel.shown) && !intro.running && !window.dialogOpen && !approvalDialog.visible && !actionsMenu.visible
        onActivated: window.goBack()
        onActivatedAmbiguously: window.goBack()  // An open tooltip also takes Escape.
    }
    function goBack() {
        if (replyPanel.enlarged) replyPanel.enlarged = ""
        else if (replyPanel.shown) replyPanel.close()
        else if (spotOpen) spotOpen = false
        else environment = false
    }
    // In a message with text, the arrows move its cursor.
    Shortcut { sequence: "Left"; enabled: roomPanel.browsing; onActivated: roomPanel.move(-1) }
    Shortcut { sequence: "Right"; enabled: roomPanel.browsing; onActivated: roomPanel.move(1) }

    property bool useMock: Quickshell.env("KORE_UI_MOCK") !== "0"
    property bool ready: false
    property string temporaryId: newTemporaryId()
    property string savedId: ""
    property string currentTitle: ""
    readonly property string sessionId: savedId || temporaryId
    property var sharedMemories: ({})  // By request, for this panel only.
    property var consultedSources: ({})  // The same, for what the API looked up.
    readonly property var sourceNames: ({reminders: "recordatorios", memories: "recuerdos", routines: "rutinas", windows: "ventanas",
        mail: "correo", whatsapp: "WhatsApp", web: "internet", screen: "pantalla"})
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
    Timer {  // The service may have started, or come back, after the panel.
        interval: 3000
        repeat: true
        running: window.visible && !window.useMock && !window.serviceAvailable && !window.busy && !window.dialogOpen && !window.approvalToken
        onTriggered: window.transport().health()
    }
    readonly property string avatarMood: approvalToken ? "approval" : greeting ? greeting
        : speaker.speaking ? "speaking" : pending && !liveText ? "thinking"
        : voice.listening && voice.mode === "dictate" ? "listening" : serviceAvailable ? "idle" : "offline"
    property string liveText: ""  // The answer while it is written. The final one takes its place.
    property string arriving: ""  // Shown a few times per second: each change lays out the whole message.
    property string spokenRequest: ""  // The request that Kore began to read before it was complete.
    Timer {
        interval: 80
        running: window.arriving !== window.liveText
        onTriggered: {
            const follow = history.atYEnd
            window.liveText = window.arriving
            if (follow) Qt.callLater(history.showLatest)
        }
    }
    function endLive() {
        arriving = ""
        liveText = ""
    }
    property string emotion: "neutral"  // Of the last reply, while it is fresh.
    Timer {  // Starts again when Kore stops speaking.
        interval: 7000
        running: window.emotion !== "neutral" && !speaker.speaking && !window.pending
        onTriggered: window.emotion = "neutral"
    }
    readonly property bool canRetry: retryingService || (messages.count > 0 && messages.get(messages.count - 1).error)
    property string pendingRequestId: ""
    property var pendingResumeAfter: null
    property string errorMessage: ""
    property bool retryingService: false
    property string copyNotice: ""
    readonly property string dictationPrivacy:
        "Cada dictado se envía a la API de voz. La frase de activación y los permisos por voz se reconocen en este equipo."
        + " Un dictado sin borrador se envía al terminar; si ya escribiste texto, se agrega para revisión."
    property string pendingSource: "text"
    property string actionText: ""  // Last text that the actions menu left in the composer.
    property var question: null  // {id, requestId, options, suggested}
    property var pendingAnswer: null
    property string approvalScope: ""
    property string approvalReason: ""
    property string approvalKind: ""
    property string approvalToken: ""
    property string approvalImage: ""  // What would be sent. Gone with the decision.
    property bool approvalLasting: false
    property var advanced: ({})
    property var speechSettings: ({})
    property var mailSettings: ({})
    property var initiativeSettings: ({})
    property var personalitySettings: ({})
    property var whatsappSettings: ({})
    onBusyChanged: {
        if (!busy && dismissedChats) Qt.callLater(releaseChats)
        if (!busy && approvalToken && visible) approvalDialog.open()
    }
    property string settingsProvider: "deepseek"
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
    function resetPanel() {
        endGreeting()
        greetingText = ""
        speaker.stop()
        emotion = "neutral"
        voice.cancelDictation()
        if (messages.count || views[temporaryId])
            dismissedChats = {action: "dismiss", source_id: temporaryId, chat_id: savedId || null}
        question = null
        pendingAnswer = null
        approvalToken = ""
        approvalImage = ""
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
        actionsMenu.close()
        chatsDialog.close()
        chatsDialog.items = []
        memoryDialog.forget()
        tasksDialog.forget()
        modesDialog.forget()
        sharedMemories = {}
        consultedSources = {}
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
        pending = false
        releaseChats()
    }
    function switchChat(id, title, entries, deletingCurrent) {
        if ((busy && cli.operation !== "chats") || approvalToken) return
        speaker.stop()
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
            views[sessionId] = {rows, draft: composer.text, pendingSource, error: errorMessage,
                                retry: retryingService, requestId: pendingRequestId, after: pendingResumeAfter}
        }
        question = null
        pendingAnswer = null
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
        composer.clear()
        submitMessage(message, null, "text")
    }
    function runAction(text, send) {
        if (busy || approvalToken) return
        if (send) return submitMessage(text, null, "text")
        if (composer.text === actionText) composer.clear()  // Only the previous action, nothing written yet.
        actionText = text
        if (!(composer.text.trim().replace(/\s+/g, " ") + " ").toLowerCase().startsWith(text))
            composer.insert(0, text)
        composer.forceActiveFocus()
        composer.cursorPosition = composer.length
    }
    function editMessage(row) {
        if (busy || approvalToken || row < 0 || row >= messages.count) return
        const original = messages.get(row)
        if (original.author !== "Tú" || original.pending) return
        editDialog.row = row
        editField.text = original.body
        editDialog.open()
    }
    function answerQuestion(option) {
        if (!question || busy || approvalToken) return
        submitMessage(option.label, null, "text", {question: question.id, option: option.id})
    }
    function submitMessage(message, resumeAfter, source, answer) {
        greeting = ""
        greetingText = ""
        speaker.stop()
        emotion = "neutral"
        spokenRequest = ""
        endLive()
        question = null
        pendingAnswer = answer || null
        pendingSource = source || "text"
        const requestId = newRequestId()
        pendingRequestId = requestId
        pendingResumeAfter = resumeAfter
        pending = true
        errorMessage = ""
        messages.append({author: "Tú", body: message, pending: true, error: false,
                         edited: resumeAfter !== null, turnId: requestId})
        transport().chat(sessionId, requestId, message, null, null, resumeAfter, pendingSource, pendingAnswer)
        Qt.callLater(history.showLatest)
    }
    function clearConversation() {
        if (busy || messages.count === 0) return
        clearDialog.open()
    }
    function addReply(session, requestId, reply, speakVolume) {
        if (session !== sessionId || requestId !== pendingRequestId) return
        const follow = history.atYEnd
        endLive()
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
        // The reply may come from the advanced API: the header keeps the chat provider.
        serviceAvailable = true
        approvalKind = ""
        pending = false
        retryingService = false
        errorMessage = ""
        if (environment) askRoom({})
        if (spokenRequest === requestId) speaker.finish()
        else if (typeof speakVolume === "number" && !useMock) speaker.speak(reply, speakVolume)
        if (follow) Qt.callLater(history.showLatest)
    }
    function failMessage(requestId, message) {
        if (!pending || requestId !== pendingRequestId) return
        endLive()
        if (spokenRequest === requestId) speaker.stop()
        spokenRequest = ""
        emotion = "neutral"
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
        endLive()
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
        transport().chat(sessionId, pendingRequestId, last.body, null, null, pendingResumeAfter, pendingSource, pendingAnswer)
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
        approvalImage = ""
        if (decision === "cancel") {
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
    }

    function refreshModels() {
        modelsLoading = true
        const providerName = providerBox.currentText
        let endpoint = endpointField.text.trim()
        if (!endpoint) {
            endpoint = defaultEndpointFor(providerName)
            endpointField.text = endpoint
        }
        transport().models(providerName, modelBox.editText.trim(), endpoint, keyField.text.trim())
    }

    function defaultEndpointFor(providerName) {
        const endpoints = {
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
            copyNotice = useMock ? "Configuración simulada" : "Configuración de voz guardada."
            copyNoticeTimer.restart()
        }
        function onMailFinished(mail, saved) {
            mailSettings = mail
            if (!saved) return
            savingSettings = false
            errorMessage = ""
            mailForm.reset()
            copyNotice = useMock ? "Configuración simulada"
                : mail.address ? "Correo conectado en solo lectura." : "Correo desconectado."
            copyNoticeTimer.restart()
        }
        function onWhatsappFinished(whatsapp, saved, warning) {
            whatsappSettings = whatsapp
            if (!saved) return
            savingSettings = false
            errorMessage = warning
            whatsappForm.reset()
        }
        function onInitiativeFinished(initiative, saved) {
            initiativeSettings = initiative
            if (!saved) return
            savingSettings = false
            errorMessage = ""
            copyNotice = useMock ? "Configuración simulada"
                : initiative.enabled ? "Kore tomará la iniciativa." : "Kore solo actuará cuando se lo pidas."
            copyNoticeTimer.restart()
        }
        function onPersonalityFinished(personality, saved) {
            personalitySettings = personality
            if (!saved) return
            savingSettings = false
            errorMessage = ""
            copyNotice = useMock ? "Configuración simulada" : "Personalidad guardada"
            copyNoticeTimer.restart()
        }
        function onPermissionsFinished(sudoOnly, tools, saved) {
            toolForm.fill(tools)
            if (!saved) askScreen({action: "list"})
            sudoOnlyBox.checked = sudoOnly
            if (!saved) return
            savingSettings = false
            errorMessage = ""
            copyNotice = useMock ? "Configuración simulada"
                : sudoOnly ? "Solo pediré autorización para sudo." : "Pediré autorización para cada acción."
            copyNoticeTimer.restart()
        }
        function onSettingsFinished(source, model, endpoint, keySet, taskSettings, speech) {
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
            mailForm.reset()
            initiativeForm.reset()
            personalityForm.reset()
            whatsappForm.reset()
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
        function onChatFinished(session, requestId, reply, _source, speakVolume, memories, consulted, felt) {
            if (consulted?.length) consultedSources = Object.assign({}, consultedSources,
                {[requestId]: consulted.map(source => sourceNames[source] || source).join(", ")})
            if (memories?.length) sharedMemories = Object.assign({}, sharedMemories, {[requestId]: memories.join(", ")})
            if (session === sessionId && requestId === pendingRequestId) emotion = felt
            addReply(session, requestId, reply, speakVolume)
        }
        function onChatProgress(session, requestId, data) {
            if (session !== sessionId || requestId !== pendingRequestId || !pending) return
            if (data.event === "start") {  // Another step: what was written before it is not the answer.
                arriving = ""
                if (spokenRequest === requestId) speaker.feed("\n")
            } else if (data.event === "emotion") {
                emotion = data.emotion
            } else if (data.event === "text") {
                arriving += data.text
                if (typeof data.speak_volume !== "number") return
                if (spokenRequest !== requestId) {
                    spokenRequest = requestId
                    speaker.begin(data.speak_volume)
                }
                speaker.feed(data.text)
            }
        }
        function onMemoriesFinished(data) { if (memoryDialog.visible) memoryDialog.finish(data) }
        function onTasksFinished(data) { if (tasksDialog.visible) tasksDialog.finish(data) }
        function onModesFinished(data) { if (modesDialog.visible) modesDialog.finish(data) }
        function onQuestionAsked(session, requestId, asked) {
            if (session !== sessionId || requestId !== pendingRequestId) return
            question = {id: asked.id, requestId, options: asked.options, suggested: asked.suggested}
            Qt.callLater(history.showLatest)
        }
        function onStopFinished(requestId, stopped) {
            if (stopped || !pending || requestId !== pendingRequestId) return
            copyNotice = "Hay una acción en curso y no se puede interrumpir."
            copyNoticeTimer.restart()
        }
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
        function onApprovalRequired(session, requestId, reason, scope, kind, token, image, lasting) {
            if (session !== sessionId || requestId !== pendingRequestId || !pending) return
            messages.setProperty(messages.count - 1, "pending", false)
            endLive()
            if (spokenRequest === requestId) speaker.finish()
            spokenRequest = ""
            approvalReason = reason
            approvalScope = scope
            approvalKind = kind
            approvalImage = /^data:image\/jpeg;base64,/.test(image || "") ? image : ""
            approvalLasting = lasting === true
            approvalToken = token
            pending = false
        }
        function onOperationFailed(operation, requestId, message) {
            if (operation === "health") failService(message)
            else if (operation === "whatsapp") {}  // The next poll tries again.
            else if (operation === "models") { modelsLoading = false; errorMessage = message }
            else if (operation === "settings" || operation === "save-settings" || operation === "save-stt" || operation === "save-permissions" || operation === "save-mail" || operation === "save-initiative" || operation === "save-personality" || operation === "save-whatsapp") {
                savingSettings = false
                errorMessage = message
            } else if (operation === "tasks") {
                if (tasksDialog.visible) tasksDialog.failure = message
            } else if (operation === "modes") {
                if (modesDialog.visible) modesDialog.failure = message
            } else if (operation === "memories") {
                if (memoryDialog.visible) memoryDialog.failure = message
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
                question = null
                messages.clear()
                errorMessage = ""
                retryingService = false
            }
        }
    }
    ListModel { id: messages }

    Component.onCompleted: {
        ready = true
        if (visible) intro.play()
        transport().health()
        if (!useMock) askRoom({})  // Kore may be resting since before.
    }

    // What only this window needs. The service does not read it.
    FileView {
        id: preferencesFile
        path: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config") + "/kore/panel.json"
        blockLoading: true  // Otherwise the 3D avatar would load first.
        printErrors: false  // The file does not exist until something is saved.
        onSaveFailed: errorMessage = "No se pudo guardar la vista elegida."
        JsonAdapter {
            id: preferences
            property string avatar: "3d"
            property string layout: "compact"
            property string walls: "green"
            property string outfit: "uniforme"
        }
    }


    AvatarStage {
        id: avatarStage
        source: Qt.resolvedUrl(preferences.avatar === "2d" ? "AsciiAvatar.qml" : "Avatar3D.qml")
        anchors.fill: parent
        anchors.leftMargin: window.split ? window.chatWidth : 0
        anchors.rightMargin: window.width - window.koreWidth
        clear: window.split
        spot: window.spot
        room: !window.environment ? null : ({
            white: preferences.walls === "white",
            night: wallClock.hours < 7 || wallClock.hours >= 19,
            resting: window.roomInfo.resting,
            closetOpen: window.closetOpen,
            unlocked: window.roomInfo.achievements,
            games: window.roomInfo.games ?? [],
            game: window.game,
            lines: window.roomInfo.reminders.map(item => roomPanel.describe(item)),
            clock: Qt.formatDateTime(wallClock.date, "HH:mm")
        })
        onUsed: name => window.useSpot(name)
        outfit: preferences.outfit
        colors: theme
        mood: window.avatarMood
        emotion: window.emotion
        running: window.visible
        mouth: speaker.mouth
        // Keep the conversation readable over the avatar.
        opacity: messages.count && !window.split ? 0.35 : 1
        Behavior on opacity { NumberAnimation { duration: 300 } }
    }
    Rectangle {
        visible: window.split
        x: window.chatWidth
        width: 1
        height: parent.height
        color: theme.border
    }

    RoomPanel {
        id: roomPanel
        readonly property bool browsing: window.environment && !window.typing && !window.dialogOpen
            && !approvalDialog.visible && !actionsMenu.visible && !(window.activeFocusItem?.parent instanceof SpinBox)
        visible: window.environment
        anchors.fill: avatarStage
        colors: theme
        spot: window.spot
        open: window.spotOpen
        working: window.busy || !!window.approvalToken
        closetOpen: window.closetOpen
        simulated: window.useMock
        info: window.roomInfo
        failure: window.roomFailure
        game: window.game
        starting: window.startingGame
        outfits: avatarStage.outfits
        worn: avatarStage.worn
        onWent: name => window.goTo(name)
        onClosed: window.spotOpen = false
        onClosetToggled: window.closetOpen = !window.closetOpen
        onExited: window.environment = false
        onMemoriesRequested: project => {
            memoryDialog.wanted = project
            memoryDialog.open()
        }
        onAsked: text => window.runAction(text, true)
        onActionsRequested: actionsMenu.open()
        onRestRequested: resting => window.askRoom({resting})
        onOutfitChosen: id => window.wear(id)
        onGameChosen: id => window.game = id
        onGameStarted: id => window.playGame(id)
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        anchors.rightMargin: window.width - window.chatWidth + 18
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            Label { text: "KORE"; color: theme.accent; font.family: theme.mono; font.pixelSize: 24; font.bold: true; font.letterSpacing: 4 }
            Label {
                text: cli.operation === "health" ? "Conectando…" : (serviceAvailable ? "● conectada" : "● sin conexión")
                color: cli.operation === "health" ? theme.muted : (serviceAvailable ? theme.accent : theme.danger)
                font.family: theme.mono
                font.pixelSize: 12
                Layout.alignment: Qt.AlignVCenter
            }
            Item { Layout.fillWidth: true }
            Label { text: useMock ? "Simulación" : (serviceAvailable ? provider : ""); color: theme.muted }
            NeonButton {
                id: settingsButton
                text: "⚙"
                Accessible.name: "Configuración de chat y voz"
                enabled: !busy
                onClicked: settingsDialog.open()
            }
            NeonButton {
                id: environmentButton
                text: "⛶"
                Layout.preferredHeight: settingsButton.height  // The symbol comes from a taller font.
                focusPolicy: Qt.TabFocus  // A click keeps the cursor in the message.
                Accessible.name: window.environment ? "Volver al panel" : "Abrir el entorno de Kore"
                ToolTip.visible: hovered
                ToolTip.text: window.environment ? "Volver al panel (Esc)" : "Pantalla completa"
                onClicked: window.environment = !window.environment
            }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: !window.useMock
            Label {
                Layout.fillWidth: true
                text: holding.running ? "Hablando de WhatsApp" : speaker.speaking ? "Kore está hablando" : voice.status
                color: voice.failure ? theme.danger : voice.listening ? theme.accent : theme.muted
                wrapMode: Text.Wrap
            }
            NeonButton {
                id: silenceButton
                visible: speaker.speaking || holding.running
                text: "Callar"
                Accessible.name: "Callar a Kore"
                onClicked: {
                    if (holding.running) hush.running = true
                    speaker.stop()
                }
            }
            NeonButton {
                id: micButton
                text: voice.listening ? "Apagar mic." : "Activar mic."
                Accessible.name: voice.listening ? "Apagar micrófono" : "Activar micrófono incluso con el panel oculto"
                ToolTip.visible: hovered
                ToolTip.text: "Escucha incluso con el panel oculto. " + window.dictationPrivacy
                onClicked: voice.listening = !voice.listening
            }
        }

        RowLayout {
            visible: window.roomInfo.resting && !window.environment
            Label { Layout.fillWidth: true; text: "Kore está descansando, sin sugerencias."; color: theme.muted }
            NeonButton { text: "Despertar"; onClicked: window.askRoom({resting: false}) }
        }

        Label {
            visible: copyNotice !== ""
            text: copyNotice
            color: theme.accent
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignRight
        }

        NeonPanel {
            Layout.fillWidth: true
            Layout.preferredHeight: identity.implicitHeight + 20
            cut: theme.radius
            color: theme.surface
            borderColor: theme.border
            RowLayout {
                anchors.fill: parent
                anchors.margins: 10
                spacing: 10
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
                            + (!useMock && serviceAvailable && provider !== "fake" ? " La API de " + provider + " recibe tus mensajes y su contexto." : "")
                        color: theme.muted
                        wrapMode: Text.Wrap
                    }
                }
                NeonButton {
                    id: chatsButton
                    text: "Chats"
                    Accessible.name: "Cambiar o guardar chat"
                    enabled: !window.busy && !window.approvalToken
                    onClicked: chatsDialog.open()
                }
                NeonButton {
                    id: memoryButton
                    text: "Memoria"
                    Accessible.name: "Ver lo que Kore recuerda"
                    enabled: !window.busy && !window.approvalToken
                    onClicked: memoryDialog.open()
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
                text: savedId ? "Este chat está vacío" : greetingText || "¿En qué trabajamos hoy?"
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                opacity: window.greeting === "asleep" ? 0 : 1
                Behavior on opacity { NumberAnimation { duration: 600 } }
                color: theme.text
                padding: 6
                background: Rectangle { color: theme.window; radius: theme.radius }  // Over the avatar.
                horizontalAlignment: Text.AlignHCenter
                font.family: theme.mono
                font.pixelSize: 17
            }
            Label {
                visible: !!savedId
                Layout.fillWidth: true
                text: "Envía un mensaje para empezar."
                color: theme.muted
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
            }
            NeonButton {
                id: recoverTemporaryButton
                visible: !!savedId && !!window.views[window.temporaryId]?.rows.length
                enabled: !window.busy
                Layout.alignment: Qt.AlignHCenter
                Layout.topMargin: 8
                text: "Volver a los mensajes del temporal"
                onClicked: window.switchChat("", "", [], false)
            }
            Item { Layout.preferredHeight: 12 }  // The avatar fills the space above.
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
            footer: Item {
                width: history.width - history.barSpace
                height: window.liveText ? livePanel.height + history.spacing : 0
                visible: window.liveText !== ""
                NeonPanel {
                    id: livePanel
                    y: history.spacing
                    width: parent.width
                    height: liveBody.implicitHeight + 22
                    cut: theme.radius
                    color: theme.surface
                    borderColor: theme.accent
                    MessageBody {
                        id: liveBody
                        x: 11
                        y: 11
                        width: parent.width - 22
                        sourceText: window.liveText
                        sender: "Kore"
                        colors: theme
                    }
                }
            }
            delegate: NeonPanel {
                id: messageRow
                required property string author
                required property string body
                required property bool pending
                required property bool error
                required property bool edited
                required property string turnId
                required property int index
                width: history.width - history.barSpace
                cut: theme.radius
                color: author === "Kore" ? theme.surface : theme.surfaceRaised
                borderColor: error ? theme.danger : author === "Kore" ? theme.border : theme.secondary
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
                                ? " · esperando respuesta · " + window.waitingSeconds + " s"
                                : messageRow.error ? " · error" : messageRow.edited ? " · editado" : "")
                            color: messageRow.pending ? theme.muted : (messageRow.error ? theme.danger
                                : messageRow.author === "Kore" ? theme.accent : theme.secondaryText)
                            font.family: theme.mono
                            font.pixelSize: 12
                            font.bold: true
                            Layout.fillWidth: true
                        }
                        NeonButton {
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
                    Label {
                        objectName: "consulted"
                        width: parent.width
                        visible: messageRow.author === "Kore" && text !== ""
                        text: window.consultedSources[messageRow.turnId]
                            ? "Consultó y envió a la API: " + window.consultedSources[messageRow.turnId] : ""
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                    Label {
                        width: parent.width
                        visible: messageRow.author === "Kore" && text !== ""
                        text: window.sharedMemories[messageRow.turnId]
                            ? "Recuerdos enviados a la API: " + window.sharedMemories[messageRow.turnId] : ""
                        color: theme.muted
                        font.pixelSize: 12
                        wrapMode: Text.Wrap
                    }
                    Loader {
                        id: questionLoader
                        width: parent.width
                        active: messageRow.author === "Kore" && !!window.question
                            && window.question.requestId === messageRow.turnId
                        visible: active
                        enabled: !window.busy && !window.approvalToken
                        sourceComponent: QuestionCard {
                            question: window.question || {options: [], suggested: 0}
                            colors: theme
                            onChosen: option => window.answerQuestion(option)
                            onCancelled: window.submitMessage("Ninguna", null, "text")
                        }
                    }
                }
            }
        }

        RowLayout {
            visible: errorMessage !== ""
            Layout.fillWidth: true
            Label { text: errorMessage; textFormat: Text.PlainText; color: theme.danger; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            NeonButton { text: "Reintentar"; visible: canRetry; enabled: !busy; Accessible.name: "Reintentar operación"; onClicked: retryError() }
        }

        NeonPanel {
            Layout.fillWidth: true
            Layout.preferredHeight: 126
            cut: theme.radius
            color: theme.surface
            borderColor: composer.activeFocus ? theme.accent : theme.border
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
                        } else if (roomPanel.browsing && (event.key === Qt.Key_Left || event.key === Qt.Key_Right)) {
                            event.accepted = true  // Nothing is written: the arrows go around the room.
                            roomPanel.move(event.key === Qt.Key_Left ? -1 : 1)
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    NeonButton {
                        id: latestButton
                        visible: history.visible && historyBar.visible && !history.atYEnd
                        text: window.chatWidth < 400 ? "↓" : "↓ Al final"
                        Layout.preferredWidth: window.chatWidth < 400 ? 36 : implicitWidth
                        Accessible.name: "Ir al final del chat"
                        onClicked: {
                            history.cancelFlick()
                            history.showLatest()
                        }
                    }
                    Item { Layout.fillWidth: true }
                    NeonButton {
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
                    NeonButton {
                        id: actionsButton
                        visible: !window.useMock
                        enabled: !window.busy && !window.approvalToken
                        Layout.preferredWidth: 42
                        text: "+"
                        Accessible.name: "Acciones"
                        ToolTip.visible: hovered && !actionsMenu.visible
                        ToolTip.text: "Buscar en internet y otras acciones"
                        onClicked: actionsMenu.visible ? actionsMenu.close() : actionsMenu.open()
                        ActionsMenu {
                            id: actionsMenu
                            colors: theme
                            y: -height - 6
                            height: Math.min(implicitHeight, window.height * 0.6)
                            onChosen: (text, send) => window.runAction(text, send)
                            onTasksRequested: tasksDialog.open()
                            onModesRequested: modesDialog.open()
                        }
                    }
                    NeonButton { text: "Limpiar"; enabled: !busy && messages.count > 0; Accessible.name: "Limpiar conversación"; onClicked: clearConversation() }
                    NeonButton {
                        // kored only stops the wait for the API: a running action is never interrupted.
                        visible: pending && !window.useMock
                        text: "Detener"
                        Accessible.name: "Detener la respuesta"
                        onClicked: cli.stop(sessionId, pendingRequestId)
                    }
                    NeonButton { text: pending ? "Enviando…" : "Enviar"; enabled: !busy && composer.text.trim() !== ""; Accessible.name: "Enviar mensaje"; onClicked: sendMessage() }
                }
            }
        }
    }

    WhatsappReply {
        id: replyPanel
        anchors { right: parent.right; top: parent.top; bottom: parent.bottom }
        width: Math.min(window.replyWidth, window.width)
        colors: theme
        mayFocus: !window.dialogOpen && !approvalDialog.visible && !actionsMenu.visible
        onShownChanged: if (!shown) composer.forceActiveFocus()
    }

    Timer {
        id: copyNoticeTimer
        interval: 1800
        onTriggered: copyNotice = ""
    }

    TasksDialog {
        id: tasksDialog
        colors: theme
        working: window.busy
        anchors.centerIn: parent
        width: Math.min(760, window.width - 24)
        height: Math.min(680, window.height - 32)
        onRequested: payload => window.transport().tasks(payload)
        onSaid: text => window.runAction(text, true)
    }

    ModesDialog {
        id: modesDialog
        colors: theme
        working: window.busy
        anchors.centerIn: parent
        width: Math.min(680, window.width - 24)
        height: Math.min(680, window.height - 32)
        onRequested: payload => window.transport().modes(payload)
        onSaid: text => window.runAction(text, true)
    }

    MemoryDialog {
        id: memoryDialog
        colors: theme
        onClosed: {
            if (!window.environment) return
            composer.forceActiveFocus()
            window.askRoom({})
        }
        working: window.busy
        anchors.centerIn: parent
        width: Math.min(420, window.width - 24)
        height: Math.min(560, window.height - 32)
        onRequested: payload => window.transport().memories(payload)
    }

    NeonDialog {
        id: chatsDialog
        colors: theme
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
            NeonButton {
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
            NeonButton {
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
                    NeonButton {
                        id: openChatButton
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: chatRow.modelData.title
                        Accessible.name: "Abrir " + text + ", " + chatRow.countText
                        background: Rectangle {
                            radius: 5
                            color: openChatButton.hovered ? theme.surfaceRaised : theme.background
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
                    NeonButton {
                        text: "Eliminar"
                        Accessible.name: "Eliminar " + modelData.title
                        onClicked: {
                            deleteDialog.chat = modelData
                            deleteDialog.open()
                        }
                    }
                }
            }
            NeonButton {
                Layout.alignment: Qt.AlignRight
                text: "Cerrar"
                onClicked: chatsDialog.close()
            }
        }
    }

    NeonDialog {
        id: deleteDialog
        colors: theme
        property var chat: ({})
        anchors.centerIn: parent
        title: "Eliminar chat"
        modal: true
        width: Math.min(360, window.width - 24)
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

    NeonDialog {
        id: settingsDialog
        colors: theme
        title: "Configuración"
        modal: true
        anchors.centerIn: parent
        width: Math.min(400, window.width - 24)
        height: Math.min(570, window.height - 24)
        standardButtons: Dialog.Cancel | Dialog.Ok
        readonly property bool editingVoice: settingsTabs.currentIndex === 1
        readonly property bool editingPermissions: settingsTabs.currentIndex === 2
        readonly property bool editingMail: settingsTabs.currentIndex === 3
        readonly property bool editingInitiative: settingsTabs.currentIndex === 4
        readonly property bool editingWhatsapp: settingsTabs.currentIndex === 5
        readonly property bool editingPersonality: settingsTabs.currentIndex === 6
        property bool loaded: false
        onOpened: {
            loaded = false
            settingsTabs.currentIndex = 0
            avatarBox.currentIndex = preferences.avatar === "2d" ? 1 : 0
            layoutBox.currentIndex = preferences.layout === "wide" ? 1 : 0
            wallsBox.currentIndex = preferences.walls === "white" ? 1 : 0
            advancedOnly.checked = false
            standardButton(Dialog.Ok).text = Qt.binding(() => editingVoice ? "Guardar voz"
                : editingPermissions ? "Guardar permisos" : editingMail ? "Guardar correo"
                : editingInitiative ? "Guardar iniciativa" : editingWhatsapp ? "Guardar avisos"
                : editingPersonality ? "Guardar estilo" : "Guardar chat")
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Ok).enabled = Qt.binding(function() {
                if (!loaded || modelsLoading || (window.busy && !(editingWhatsapp && cli.polling))) return false
                if (editingVoice) return audioForm.valid
                if (editingPermissions || editingInitiative) return true
                if (editingMail) return mailForm.valid
                if (editingWhatsapp) return whatsappForm.linked
                if (editingPersonality) return personalityForm.valid
                return modelBox.editText.trim() !== ""
            })
            keyField.clear()
            audioForm.apiKey = ""
            mailForm.password = ""
            transport().settings()
        }
        onRejected: { keyField.clear(); audioForm.apiKey = ""; mailForm.password = "" }
        onAccepted: {
            savingSettings = true
            if (editingVoice) {
                transport().saveSpeech(audioForm.modelName.trim(),
                    audioForm.endpoint.trim(), audioForm.apiKey.trim(), audioForm.output)
            } else if (editingPermissions) {
                transport().savePermissions(sudoOnlyBox.checked, toolForm.values)
            } else if (editingMail) {
                transport().saveMail(mailForm.address.trim(), mailForm.password, mailForm.notify)
            } else if (editingInitiative) {
                transport().saveInitiative(initiativeForm.values)
            } else if (editingPersonality) {
                preferences.avatar = avatarBox.currentIndex === 1 ? "2d" : "3d"
                preferences.layout = layoutBox.currentIndex === 1 ? "wide" : "compact"
                preferences.walls = wallsBox.currentIndex === 1 ? "white" : "green"
                if (!window.useMock) preferencesFile.writeAdapter()
                transport().savePersonality(personalityForm.result)
            } else if (editingWhatsapp) {
                transport().saveWhatsapp("notify", whatsappForm.notify, whatsappForm.voice)
            } else {
                transport().saveSettings(providerBox.currentText, modelBox.editText.trim(),
                    endpointField.text.trim(), keyField.text.trim(), advancedOnly.checked)
            }
            keyField.clear()
            audioForm.apiKey = ""
            mailForm.password = ""
        }
        contentItem: ColumnLayout {
            spacing: 8
            TabBar {
                id: settingsTabs
                font.pixelSize: 12  // Seven tabs fit in the narrow panel.
                Layout.fillWidth: true
                enabled: settingsDialog.loaded && !modelsLoading
                TabButton { text: "Chat"; width: implicitWidth; horizontalPadding: 3 }
                TabButton { text: "Voz y audio"; width: implicitWidth; horizontalPadding: 3 }
                TabButton { text: "Permisos"; width: implicitWidth; horizontalPadding: 3 }
                TabButton { text: "Correo"; width: implicitWidth; horizontalPadding: 3 }
                TabButton { text: "Iniciativa"; width: implicitWidth; horizontalPadding: 3 }
                TabButton { text: "WhatsApp"; width: implicitWidth; horizontalPadding: 3 }
                TabButton { text: "Estilo"; Accessible.name: "Personalidad"; width: implicitWidth; horizontalPadding: 3 }
                onCurrentIndexChanged: if (settingsScroll?.contentItem) settingsScroll.contentItem.contentY = 0
            }
            ScrollView {
                id: settingsScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                contentHeight: settingsDialog.editingVoice ? audioForm.implicitHeight
                    : settingsDialog.editingPermissions ? permissionsForm.implicitHeight
                    : settingsDialog.editingMail ? mailForm.implicitHeight
                    : settingsDialog.editingInitiative ? initiativeForm.implicitHeight
                    : settingsDialog.editingWhatsapp ? whatsappForm.implicitHeight
                    : settingsDialog.editingPersonality ? styleForm.implicitHeight : chatForm.implicitHeight
                clip: true
                enabled: settingsDialog.loaded && !modelsLoading
                ColumnLayout {
                    id: chatForm
                    width: settingsScroll.availableWidth
                    spacing: 6
                    visible: settingsTabs.currentIndex === 0
                    CheckBox {
                        id: advancedOnly
                        text: "Configurar API para tareas avanzadas"
                        onToggled: window.selectSettingsMode()
                    }
                    Label { text: advancedOnly.checked ? "Proveedor avanzado" : "Proveedor del chat"; color: theme.text }
                    ComboBox {
                        id: providerBox
                        Layout.fillWidth: true
                        model: ["deepseek", "gemini", "gpt", "grok"]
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
                    NeonButton { text: modelsLoading ? "Consultando…" : "Detectar modelos"; onClicked: refreshModels() }
                    Label { text: "Dirección del servicio"; color: theme.text }
                    TextField { id: endpointField; Layout.fillWidth: true; placeholderText: "Endpoint"; onTextEdited: keyField.text = "" }
                    TextField {
                        id: keyField
                        Layout.fillWidth: true
                        readonly property bool savedKey: advancedOnly.checked
                            ? advanced.keySet === true && providerBox.currentText === advanced.provider
                                && modelBox.editText.trim() === advanced.model && endpointField.text.trim() === advanced.endpoint
                            : settingsApiKeySet && providerBox.currentText === settingsProvider
                                && modelBox.editText.trim() === settingsModel && endpointField.text.trim() === settingsEndpoint
                        placeholderText: savedKey ? "Clave guardada (dejar vacío para conservarla)" : "API key"
                        echoMode: TextInput.Password
                    }
                    Label {
                        Layout.fillWidth: true
                        text: advancedOnly.checked ? "Se usará para archivos, código, tareas complejas y búsquedas web. No cambia el chat habitual."
                            : "Elige el modelo antes de pegar la clave. Los mensajes nuevos se enviarán a esta API."
                        textFormat: Text.PlainText
                        color: theme.muted
                        wrapMode: Text.Wrap
                    }
                }
                ColumnLayout {
                    id: permissionsForm
                    width: settingsScroll.availableWidth
                    spacing: 6
                    visible: settingsDialog.editingPermissions
                    CheckBox {
                        id: sudoOnlyBox
                        text: "Pedir autorización solo para sudo"
                    }
                    Label {
                        Layout.fillWidth: true
                        text: sudoOnlyBox.checked
                            ? "Kore abrirá, cerrará y moverá programas, cambiará archivos y ejecutará comandos sin preguntar, también por voz. "
                                + "Un comando sin sudo puede borrar tus archivos personales. Solo preguntará antes de usar sudo y al guardar o revocar rutinas."
                            : "Kore preguntará antes de cada acción. Las rutinas guardadas se ejecutan al escribirlas."
                        textFormat: Text.PlainText
                        color: sudoOnlyBox.checked ? theme.danger : theme.muted
                        wrapMode: Text.Wrap
                    }
                    ToolSettingsForm {
                        id: toolForm
                        Layout.fillWidth: true
                        colors: theme
                    }
                    ScreenSettingsForm {
                        id: screenForm
                        Layout.fillWidth: true
                        colors: theme
                        onRevoked: program => window.askScreen({action: "revoke", program})
                    }
                }
                MailSettingsForm {
                    id: mailForm
                    width: settingsScroll.availableWidth
                    visible: settingsDialog.editingMail
                    colors: theme
                    simulated: window.useMock
                    saved: window.mailSettings
                    onDisconnectRequested: {
                        savingSettings = true
                        settingsDialog.close()
                        transport().disconnectMail()
                    }
                }
                InitiativeSettingsForm {
                    id: initiativeForm
                    width: settingsScroll.availableWidth
                    visible: settingsDialog.editingInitiative
                    colors: theme
                    saved: window.initiativeSettings
                }
                ColumnLayout {
                    id: styleForm
                    width: settingsScroll.availableWidth
                    spacing: 6
                    visible: settingsDialog.editingPersonality
                    Label { text: "Avatar"; color: theme.text }
                    ComboBox {
                        id: avatarBox
                        Layout.fillWidth: true
                        Accessible.name: "Avatar"
                        model: ["3D", "2D, dibujado con texto"]
                    }
                    Label {
                        Layout.fillWidth: true
                        text: avatarBox.currentIndex === 1 ? "Usa menos memoria y gráficos."
                            : preferences.avatar === "3d" && avatarStage.replaced
                                ? "No se pudo cargar el modelo 3D: falta Qt Quick 3D o el modelo convertido. Se muestra el 2D."
                                : "Se mueve y gesticula. Sin el modelo 3D instalado se muestra el 2D."
                        color: theme.muted
                        wrapMode: Text.Wrap
                    }
                    Label { text: "Vista"; color: theme.text }
                    ComboBox {
                        id: layoutBox
                        Layout.fillWidth: true
                        enabled: avatarBox.currentIndex === 0  // Only for the 3D avatar.
                        Accessible.name: "Vista"
                        model: ["Compacta, Kore detrás del chat", "Ancha, Kore a la derecha"]
                    }
                    Label { text: "Paredes de la habitación"; color: theme.text }
                    ComboBox {
                        id: wallsBox
                        Layout.fillWidth: true
                        enabled: avatarBox.currentIndex === 0
                        Accessible.name: "Paredes de la habitación"
                        model: ["Verde pastel", "Blanco"]
                    }
                    PersonalitySettingsForm {
                        id: personalityForm
                        Layout.fillWidth: true
                        colors: theme
                        saved: window.personalitySettings
                    }
                }
                WhatsappSettingsForm {
                    id: whatsappForm
                    width: settingsScroll.availableWidth
                    visible: settingsDialog.editingWhatsapp
                    colors: theme
                    saved: window.whatsappSettings
                    onLinkRequested: transport().saveWhatsapp("link", whatsappForm.notify, whatsappForm.voice)
                    onUnlinkRequested: transport().saveWhatsapp("unlink", whatsappForm.notify, whatsappForm.voice)
                }
                Timer {  // The code changes every few seconds. Nothing is polled elsewhere.
                    interval: 2000
                    repeat: true
                    running: settingsDialog.visible && settingsDialog.loaded && settingsDialog.editingWhatsapp
                    onTriggered: if (!window.busy) window.transport().whatsapp()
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

    NeonDialog {
        id: editDialog
        colors: theme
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

    NeonDialog {
        id: clearDialog
        colors: theme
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


    NeonDialog {
        id: sourceDialog
        colors: theme
        property string address: ""
        title: "Abrir fuente en el navegador"
        anchors.centerIn: parent
        modal: true
        width: Math.min(400, window.width - 24)
        height: Math.min(310, window.height - 36)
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

    NeonDialog {
        id: approvalDialog
        colors: theme
        anchors.centerIn: parent
        readonly property bool launching: window.approvalKind === "launch"
        readonly property bool desktop: window.approvalKind === "desktop"
        readonly property bool routine: window.approvalKind === "routine"
        readonly property bool command: window.approvalKind === "command"
        readonly property bool message: window.approvalKind === "message"
        readonly property bool agent: window.approvalKind === "agent"
        readonly property bool reminder: window.approvalKind === "reminder"
        readonly property bool search: window.approvalKind === "search"
        readonly property bool view: window.approvalKind === "view"
        readonly property bool buttonsOnly: routine || agent  // The voice does not identify the speaker.
        title: routine ? "Permiso persistente" : desktop ? "Confirmar cambio de escritorio"
            : launching ? "Confirmar apertura" : command ? "Confirmar comando" : message ? "Confirmar WhatsApp" : agent ? "Tarea para Claude Code"
            : reminder ? "Confirmar aviso" : search ? "Confirmar búsqueda" : view ? "Mirar la pantalla" : "Revisar cambio en el sistema"
        modal: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        width: Math.min(400, window.width - 24)
        height: Math.min((launching || reminder || search ? 350 : 500) + (voice.listening ? 60 : 0), window.height - 36)
        standardButtons: Dialog.Cancel | Dialog.Ok
        onOpened: {
            standardButton(Dialog.Ok).text = routine ? "Confirmar permiso" : desktop ? "Aplicar"
                : launching ? "Abrir" : command ? "Ejecutar" : message ? "Enviar" : agent ? "Confirmar"
                : reminder ? "Crear" : search ? "Buscar" : view ? "Solo esta vez" : "Aplicar cambio"
            standardButton(Dialog.Cancel).text = "Cancelar"
            standardButton(Dialog.Cancel).forceActiveFocus()
            reviewScroll.contentItem.contentY = 0
        }
        contentItem: ColumnLayout {
            Label {
                Layout.fillWidth: true
                text: window.approvalReason
                textFormat: Text.PlainText
                color: window.approvalKind === "apply" || approvalDialog.command ? theme.danger : theme.accent
                font.bold: true
                wrapMode: Text.Wrap
            }
            Image {
                objectName: "approvalImage"
                visible: approvalDialog.view
                Layout.fillWidth: true
                Layout.preferredHeight: 190
                source: window.approvalImage
                cache: false
                asynchronous: true
                fillMode: Image.PreserveAspectFit
                Accessible.name: "Imagen que se enviaría"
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
                text: approvalDialog.routine ? "Solo puedes cambiar permisos persistentes con los botones del panel."
                    : approvalDialog.desktop ? "Permiso de una sola vez. Revisa los pasos; no se modifica la configuración de Hyprland."
                    : approvalDialog.launching ? "Permiso de una sola vez. La apertura se resuelve localmente."
                    : approvalDialog.message ? "Se enviará una sola vez con tu cuenta. Revisa el destinatario y el texto."
                    : approvalDialog.agent ? "Se confirma con los botones del panel, no por voz."
                    : approvalDialog.view ? "Revisa la imagen: se envía tal como la ves."
                    : "Autorizas solo esta operación."
                color: theme.muted
                wrapMode: Text.Wrap
            }
            NeonButton {
                objectName: "viewAlways"
                visible: approvalDialog.view && window.approvalLasting
                Layout.fillWidth: true
                text: "Siempre en estos programas"
                // Never by voice, which does not identify the speaker.
                onClicked: {
                    window.decideApproval("view_always")
                    approvalDialog.close()
                }
            }
            RowLayout {
                visible: voice.listening && !approvalDialog.buttonsOnly
                Layout.fillWidth: true
                Label {
                    Layout.fillWidth: true
                    text: !window.active ? "Enfoca Kore para decidir por voz."
                        : voice.ready && voice.reviewing && voice.phrase
                        ? "Di «" + voice.phrase + "» o «rechazo»." : "Preparando voz…"
                    color: theme.accent
                    wrapMode: Text.Wrap
                }
                NeonButton { text: "Apagar mic."; onClicked: voice.listening = false }
            }
        }
        onAccepted: window.decideApproval(window.approvalKind)
        onRejected: window.decideApproval("cancel")
    }

    AsciiIntro {
        id: intro
        // What needs the user now is never covered.
        readonly property bool interrupted: window.dialogOpen || !!window.approvalToken || window.pending || replyPanel.shown
        onInterruptedChanged: if (interrupted) skip()
        anchors.fill: parent
        colors: theme
    }
    Connections {
        target: composer
        function onTextChanged() { if (composer.text) intro.skip() }
    }
    Shortcut {
        sequence: "Escape"
        enabled: intro.running
        onActivated: intro.skip()
        onActivatedAmbiguously: intro.skip()
    }
}
