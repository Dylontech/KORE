import QtQuick
import Quickshell.Io

Item {
    id: voice
    property bool listening: false
    property bool paused: false
    property bool reviewing: false
    property bool ready: false
    property string speechMode: "local"
    property bool transcribing: false
    property string transcription: ""
    property string phrase: ""
    property string failure: ""
    property bool manualPending: false
    property bool stopAfterManualDictation: false
    property bool stoppingWorker: false
    property int epoch: 0
    readonly property string mode: paused ? "pause" : reviewing ? "review"
        : dictation.running ? "dictate" : "wake"
    readonly property string status: failure || (!listening ? "Micrófono apagado"
        : !ready ? "Preparando micrófono…"
        : paused ? "Voz en pausa"
        : reviewing ? "Revisa el permiso"
        : transcribing ? "Transcribiendo audio con API…"
        : dictation.running ? (speechMode === "api" ? "Te escucho · 100 % API"
            : speechMode === "hybrid" ? "Te escucho · híbrido" : "Te escucho · local")
        : "Di «Oye Kore» · incluso oculto")
    signal wake()
    signal message(string text)
    signal dictationFailed(string reason)
    signal decision(bool approved)

    function disarm() { dictation.stop() }
    function cancelDictation() {
        manualPending = false
        if (stopAfterManualDictation) listening = false
        else disarm()
    }
    function toggleManualDictation() {
        if (paused || reviewing) return
        if (manualPending || dictation.running) {
            cancelDictation()
            return
        }
        stopAfterManualDictation = !listening
        if (!listening || !ready) {
            manualPending = true
            listening = true
            return
        }
        dictation.restart()
    }
    function syncMode() {
        ++epoch
        transcribing = false
        dictation.interval = 15000
        ready = false
        phrase = ""
        if (listening && worker.running)
            worker.write(JSON.stringify({mode, epoch, manual: manualPending}) + "\n")
    }
    function fail(reason) {
        failure = reason
        listening = false
    }
    function receive(data) {
        if (!listening) return
        if (data.event === "error") {
            fail(data.text)
            return
        }
        if (data.epoch !== epoch) return
        if (data.event === "ready") {
            startup.stop()
            speechMode = data.speech_mode || (data.hybrid ? "hybrid" : "local")
            // Allow the worker to finish its 15 s clip and verify the session.
            if (mode === "dictate" && speechMode === "api") dictation.interval = 18000
            phrase = data.phrase
            ready = true
            if (manualPending && !paused && !reviewing) {
                manualPending = false
                dictation.restart()
            }
            return
        }
        if (!ready || paused) return
        if (mode === "wake" && data.event === "wake") {
            wake()
            dictation.restart()
        } else if (mode === "dictate" && data.event === "transcribing") {
            transcribing = true
            // Changing interval resets elapsed time; restart would change mode and epoch.
            dictation.interval = 11000
        } else if (mode === "dictate" && ["message", "dictation_failed"].includes(data.event) && data.text?.trim()) {
            cancelDictation()
            if (data.event === "dictation_failed") {
                dictationFailed(data.text)
                return
            }
            transcription = data.transcription || ""
            message(data.text.trim())
            transcription = ""
        } else if (mode === "review" && phrase && ["approve", "reject"].includes(data.event)) {
            decision(data.event === "approve")
        }
    }

    onModeChanged: {
        if (paused || reviewing) {
            cancelDictation()
        }
        syncMode()
    }
    onListeningChanged: {
        if (listening) {
            failure = ""
            startup.restart()
            worker.running = true
        } else {
            manualPending = false
            stopAfterManualDictation = false
            stoppingWorker = true
            startup.stop()
            worker.running = false
            disarm()
            syncMode()
        }
    }
    Timer {
        id: startup
        interval: 15000
        onTriggered: voice.fail("No se pudo iniciar la voz. Revisa korectl y PipeWire.")
    }
    Timer {
        id: dictation
        interval: 15000
        onTriggered: {
            if (voice.stopAfterManualDictation) {
                voice.stopAfterManualDictation = false
                voice.listening = false
            }
        }
    }
    Process {
        id: worker
        command: ["korectl", "voice"]
        stdinEnabled: true
        onStarted: {
            voice.stoppingWorker = false
            voice.syncMode()
        }
        stdout: SplitParser {
            onRead: function(line) {
                let data
                try { data = JSON.parse(line) }
                catch (_) { voice.fail("Respuesta de voz inválida."); return }
                voice.receive(data)
            }
        }
        onExited: {
            if (voice.stoppingWorker) {
                voice.stoppingWorker = false
                return
            }
            if (voice.listening) voice.fail("La escucha se detuvo. Revisa korectl y PipeWire.")
        }
    }
}
