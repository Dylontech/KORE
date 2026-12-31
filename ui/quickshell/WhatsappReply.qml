import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Io

// Recent messages of one chat and a box to answer, beside Kore. The service knows whose chat the token is.
Item {
    id: reply
    required property Theme colors
    property bool shown: false
    property bool mayFocus: true  // Not while a dialog waits for an answer.
    property string token: ""
    property string name: ""
    property string detail: ""
    property bool loaded: false
    property bool online: true
    property bool sending: false
    property string problem: ""
    property var files: ({})  // By message: {path, moves, …}, {loading} or {error}.
    property var drafts: ({})
    property string enlarged: ""
    property string playingId: ""
    property bool stopped: false  // By the user or the window: not a failure.
    readonly property bool playing: player.running
    readonly property string draftKey: name + "\n" + detail
    readonly property alias rows: rows
    readonly property alias list: list
    readonly property alias composer: composer

    visible: shown
    clip: true

    function open(newToken) {
        leave()
        token = newToken
        if (!shown) {
            shown = true
            unfold.restart()
        }
        refresh()
    }
    function close() {
        if (!shown) return
        leave()
        shown = false
    }
    function leave() {
        if (loaded) drafts[draftKey] = composer.text
        stopped = true
        player.running = false
        if (token) actions.call("whatsapp-chat", {token, close: true})
        token = ""
        loaded = false
        sending = false
        name = ""
        detail = ""
        problem = ""
        enlarged = ""
        files = {}
        rows.clear()
        list.atNewest = true
        composer.clear()
        firstLoader.queue = []
        secondLoader.queue = []
    }
    function refresh() { if (token && !poll.current) poll.call("whatsapp-chat", {token}) }
    function send() {
        const text = composer.text.trim()
        if (!text || sending || !loaded || composer.inputMethodComposing) return
        sending = true
        problem = ""
        list.atNewest = true
        actions.call("whatsapp-chat", {token, text})
    }
    function show(chat) {
        online = chat.online
        if (!loaded) {
            name = chat.name
            detail = chat.detail
            loaded = true
            composer.text = drafts[draftKey] || ""
            composer.cursorPosition = composer.length
            if (mayFocus) composer.forceActiveFocus()
        }
        // Newest first. Rows that stay are not touched, so that nothing jumps or restarts.
        const known = new Set(chat.messages.map(item => item.id))
        for (let i = rows.count - 1; i >= 0; --i) if (!known.has(rows.get(i).number)) rows.remove(i)
        const last = chat.messages.length - 1
        for (let i = 0; i <= last; ++i) {
            const item = chat.messages[last - i]
            if (i < rows.count && rows.get(i).number === item.id) {
                if (rows.get(i).body !== item.text) rows.setProperty(i, "body", item.text)
                continue
            }
            for (let k = i + 1; k < rows.count; ++k) if (rows.get(k).number === item.id) { rows.remove(k); break }
            rows.insert(i, {number: item.id, mine: item.mine, body: item.text, kind: item.kind || "",
                            seconds: item.seconds || 0, thumb: item.thumb || "",
                            when: Qt.formatDateTime(new Date(item.time * 1000), "d/M hh:mm")})
        }
        list.settle()
    }
    function load(number) {
        if (files[number]?.path || files[number]?.loading) return
        files = Object.assign({}, files, {[number]: {loading: true}})
        const loader = firstLoader.queue.length + !!firstLoader.current <= secondLoader.queue.length + !!secondLoader.current
            ? firstLoader : secondLoader
        loader.call("whatsapp-media", {token, message: number})
    }
    function received(request, data) {
        if (request.payload.token !== token) return
        const number = request.payload.message
        files = Object.assign({}, files, {[number]: data.ok ? data.media : {error: data.error?.message || "No disponible."}})
        if (data.ok && ["audio", "video"].includes(data.media.kind)) play(number)
    }
    function play(number) {
        const file = files[number]
        if (!file?.path) { load(number); return }
        if (file.kind === "video") { Qt.openUrlExternally("file://" + file.path); return }
        const again = playingId === number && player.running
        stopped = true
        player.running = false
        if (again) return
        playingId = number
        player.command = ["pw-play", "--properties", "application.name=Kore", file.path]
        Qt.callLater(() => { player.running = true })
    }
    function length(seconds) { return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") }

    ListModel { id: rows }
    Timer {
        interval: 2000
        repeat: true
        running: !!reply.token
        onTriggered: reply.refresh()
    }
    Process {
        id: player
        onStarted: reply.stopped = false
        onExited: function(code, _status) {
            if (code !== 0 && !reply.stopped) reply.problem = "No pude reproducir ese audio. Escúchalo en tu teléfono."
        }
    }
    Korectl { id: firstLoader; onFinished: (request, data) => reply.received(request, data) }
    Korectl { id: secondLoader; onFinished: (request, data) => reply.received(request, data) }
    Korectl {
        id: poll
        onFinished: function(request, data) {
            if (request.payload.token !== reply.token) return
            if (data.ok) reply.show(data.chat)
            else reply.problem = data.error?.message || "Error del servicio."
        }
    }
    Korectl {
        id: actions
        onFinished: function(request, data) {
            if (request.payload.token !== reply.token) return
            reply.sending = false
            if (data.ok && data.sent) composer.clear()
            // The text stays: only the user decides whether to try again.
            else reply.problem = data.reason || data.error?.message || "Error del servicio."
            if (data.ok && data.chat) reply.show(data.chat)
            if (reply.mayFocus) composer.forceActiveFocus()
        }
    }

    NumberAnimation { id: unfold; target: sheet; property: "x"; from: -reply.width; to: 0; duration: 220; easing.type: Easing.OutCubic }
    Rectangle {
        id: sheet
        width: parent.width
        height: parent.height
        color: reply.colors.dialog
        MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons; onWheel: wheel => wheel.accepted = true }
        Rectangle { width: 1; height: parent.height; color: reply.colors.border }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 12
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                Label {
                    Layout.fillWidth: true
                    text: reply.name || "Abriendo chat…"
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: reply.colors.accent
                    font.bold: true
                }
                Label { text: reply.detail; textFormat: Text.PlainText; color: reply.colors.muted; font.pixelSize: 11 }
                NeonButton {
                    text: "✕"
                    Accessible.name: "Cerrar el chat de WhatsApp"
                    ToolTip.visible: hovered
                    ToolTip.text: "Cerrar (Esc)"
                    onClicked: reply.close()
                }
            }

            ListView {
                id: list
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: 6
                cacheBuffer: 0  // Only what is in view is downloaded.
                verticalLayoutDirection: ListView.BottomToTop
                model: rows
                ScrollBar.vertical: ScrollBar { id: bar }
                // The newest one is the first row. Heights settle after it is added and as pictures arrive.
                property bool atNewest: true
                function settle() { if (atNewest) Qt.callLater(positionViewAtBeginning) }
                onContentYChanged: if (moving || bar.pressed) atNewest = atYEnd
                onContentHeightChanged: settle()
                onHeightChanged: settle()
                delegate: Item {
                    id: row
                    required property string number
                    required property bool mine
                    required property string body
                    required property string kind
                    required property int seconds
                    required property string thumb
                    required property string when
                    readonly property var file: reply.files[number] || ({})
                    readonly property bool visual: kind === "image" || kind === "sticker"
                    readonly property string caption: kind && !file.error ? body.replace(/^\[[^\]]+\] ?/, "") : body
                    width: ListView.view.width
                    height: bubble.height
                    Component.onCompleted: if (visual) reply.load(number)

                    Rectangle {
                        id: bubble
                        anchors.right: row.mine ? parent.right : undefined
                        anchors.rightMargin: 10
                        width: Math.min(row.width * 0.82, Math.max(content.implicitWidth, 60) + 20)
                        height: content.implicitHeight + 14
                        radius: 8
                        color: row.mine ? "#b8154034" : reply.colors.surfaceRaised
                        ColumnLayout {
                            id: content
                            anchors.fill: parent
                            anchors.margins: 7
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 4
                            Loader {
                                id: holder
                                Layout.preferredWidth: item?.width ?? 0
                                Layout.preferredHeight: item?.height ?? 0
                                readonly property real limit: row.kind === "sticker" ? 130 : 230
                                active: row.visual && !!row.file.path
                                visible: active
                                sourceComponent: row.file.moves ? moving : still
                                Component {
                                    id: still
                                    Image {
                                        readonly property real scaling: Math.min(1, holder.limit / Math.max(1, implicitWidth, implicitHeight))
                                        source: "file://" + row.file.path
                                        sourceSize: Qt.size(480, 480)
                                        autoTransform: true
                                        asynchronous: true
                                        fillMode: Image.PreserveAspectFit
                                        width: implicitWidth * scaling
                                        height: implicitHeight * scaling
                                        Accessible.name: row.kind === "sticker" ? "Sticker" : "Foto"
                                        MouseArea {
                                            anchors.fill: parent
                                            enabled: row.kind === "image"
                                            cursorShape: Qt.PointingHandCursor
                                            onClicked: reply.enlarged = row.file.path
                                        }
                                    }
                                }
                                Component {
                                    id: moving
                                    AnimatedImage {
                                        source: "file://" + row.file.path
                                        cache: false
                                        playing: reply.visible
                                        fillMode: Image.PreserveAspectFit
                                        width: holder.limit
                                        height: holder.limit
                                        Accessible.name: "Sticker animado"
                                    }
                                }
                            }
                            Image {
                                visible: !!row.thumb
                                source: row.thumb
                                Layout.preferredWidth: 180
                                Layout.preferredHeight: 110
                                fillMode: Image.PreserveAspectCrop
                            }
                            NeonButton {
                                visible: row.kind === "audio" || row.kind === "video"
                                enabled: !row.file.loading
                                text: row.file.loading ? "Descargando…"
                                    : (row.kind === "video" ? "▶ Ver video "
                                       : reply.playing && reply.playingId === row.number ? "■ Parar " : "▶ Audio ") + reply.length(row.seconds)
                                onClicked: reply.play(row.number)
                            }
                            Label {
                                Layout.fillWidth: true
                                Layout.maximumWidth: row.width * 0.82 - 20
                                visible: !!text
                                text: row.caption || (row.visual && row.file.loading ? "Cargando…" : "")
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: reply.colors.text
                            }
                            Label {
                                Layout.fillWidth: true
                                Layout.maximumWidth: row.width * 0.82 - 20
                                visible: !!row.file.error
                                text: row.file.error || ""
                                textFormat: Text.PlainText
                                wrapMode: Text.Wrap
                                color: reply.colors.danger
                                font.pixelSize: 11
                            }
                            Label { text: row.when; color: reply.colors.muted; font.pixelSize: 10 }
                        }
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                visible: !!text
                text: reply.problem || (reply.online ? "" : "WhatsApp no está conectado: puede faltar lo más reciente.")
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: reply.colors.danger
            }
            RowLayout {
                Layout.fillWidth: true
                ScrollView {
                    Layout.fillWidth: true
                    Layout.maximumHeight: 110
                    TextArea {
                        id: composer
                        enabled: reply.loaded
                        readOnly: reply.sending
                        placeholderText: "Escribe un mensaje"
                        textFormat: TextEdit.PlainText
                        wrapMode: TextEdit.Wrap
                        Accessible.name: "Respuesta de WhatsApp"
                        Keys.onPressed: function(event) {
                            if (![Qt.Key_Return, Qt.Key_Enter].includes(event.key) || event.modifiers & Qt.ShiftModifier) return
                            event.accepted = true
                            reply.send()
                        }
                    }
                }
                NeonButton {
                    text: reply.sending ? "Enviando…" : "Enviar"
                    enabled: reply.loaded && reply.online && !reply.sending && composer.text.trim() !== ""
                    onClicked: reply.send()
                }
            }
        }

        Rectangle {
            anchors.fill: parent
            visible: !!reply.enlarged
            color: "#f2020605"
            Image {
                anchors.fill: parent
                anchors.margins: 8
                source: reply.enlarged ? "file://" + reply.enlarged : ""
                sourceSize: Qt.size(2000, 2000)
                autoTransform: true
                asynchronous: true
                fillMode: Image.PreserveAspectFit
            }
            MouseArea { anchors.fill: parent; onClicked: reply.enlarged = "" }
        }
    }
}
