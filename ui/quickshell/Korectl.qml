import QtQuick
import Quickshell.Io

// One request after another, apart from the operations of the main panel.
Item {
    id: runner
    property var queue: []
    property var current: null
    property var answer: null
    signal finished(var request, var data)

    function call(operation, payload) {
        queue = queue.concat([{operation, payload}])
        next()
    }
    function next() {
        if (current || process.running || !queue.length) return
        current = queue[0]
        queue = queue.slice(1)
        answer = null
        process.command = ["korectl", current.operation]
        starting.restart()
        process.running = true
    }
    function finish(problem) {
        if (!current) return
        const request = current
        const data = answer || {ok: false, error: {message: problem}}
        current = null
        finished(request, data)
        Qt.callLater(next)
    }

    Timer {
        id: starting
        interval: 3000
        onTriggered: {
            process.running = false
            runner.finish("No se pudo iniciar korectl. Revisa el entorno de Kore.")
        }
    }
    Process {
        id: process
        stdinEnabled: true
        onStarted: {
            starting.stop()
            write(JSON.stringify(runner.current.payload) + "\n")
        }
        stdout: SplitParser {
            onRead: function(line) {
                try { runner.answer = JSON.parse(line) } catch (_) {}
            }
        }
        onExited: runner.finish("El servicio de Kore no respondió.")
    }
}
