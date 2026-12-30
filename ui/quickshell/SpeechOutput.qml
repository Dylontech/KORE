import QtQuick
import Quickshell.Io

// Reads one reply aloud. The microphone stays paused while speaking is true.
Item {
    id: output
    property bool speaking: false
    property string queued: ""
    // What the mouth does now: a vowel ("" when closed) and its opening from 0 to 1.
    property var mouth: closed
    readonly property var closed: ({vowel: "", level: 0})
    property var sentences: []
    signal failed(string reason)

    function speak(text, volume) {
        queued = JSON.stringify({text, volume}) + "\n"
        speaking = true
        tail.stop()
        sentences = []
        limit.restart()
        // A reply being silenced must exit before the next one starts.
        if (worker.running) worker.running = false
        else worker.running = true
    }
    function stop() {
        queued = ""
        sentences = []
        if (worker.running) worker.running = false
        else if (speaking) tail.restart()
    }

    function receive(message) {
        if (message.event !== "mouth") { failed(message.text); return }
        sentences = sentences.concat({at: Date.now() + message.delay * 1000, step: message.step * 1000,
                                      vowels: message.vowels, levels: message.levels})
    }
    function mouthAt(time) {
        for (const sentence of sentences) {
            const index = Math.floor((time - sentence.at) / sentence.step)
            const level = Number(sentence.levels[index] || 0) / 9
            if (level) return {vowel: sentence.vowels[index], level}
        }
        return closed
    }

    Timer {
        interval: 33
        repeat: true
        running: output.speaking && output.sentences.length > 0
        onTriggered: output.mouth = output.mouthAt(Date.now())
        onRunningChanged: if (!running) output.mouth = output.closed
    }
    Timer {
        id: tail  // Let the echo of the last word fade before listening again.
        interval: 300
        onTriggered: {
            limit.stop()
            output.speaking = false
        }
    }
    Timer {
        id: limit
        interval: 90000
        onTriggered: output.stop()
    }
    Process {
        id: worker
        command: ["korectl", "speak"]
        stdinEnabled: true
        onStarted: {
            if (output.queued) write(output.queued)
            output.queued = ""
        }
        stdout: SplitParser {
            onRead: function(line) {
                try { output.receive(JSON.parse(line)) }
                catch (_) { output.failed("Respuesta de voz inválida.") }
            }
        }
        onExited: {
            if (output.queued) Qt.callLater(() => { worker.running = true })
            else tail.restart()
        }
    }
}
