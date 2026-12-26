import QtQuick
import Quickshell.Io

// Reads one reply aloud. The microphone stays paused while speaking is true.
Item {
    id: output
    property bool speaking: false
    property string queued: ""
    signal failed(string reason)

    function speak(text, volume) {
        queued = JSON.stringify({text, volume}) + "\n"
        speaking = true
        tail.stop()
        limit.restart()
        // A reply being silenced must exit before the next one starts.
        if (worker.running) worker.running = false
        else worker.running = true
    }
    function stop() {
        queued = ""
        if (worker.running) worker.running = false
        else if (speaking) tail.restart()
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
                try { output.failed(JSON.parse(line).text) }
                catch (_) { output.failed("Respuesta de voz inválida.") }
            }
        }
        onExited: {
            if (output.queued) Qt.callLater(() => { worker.running = true })
            else tail.restart()
        }
    }
}
