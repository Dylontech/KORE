import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Column {
    id: root
    required property string sourceText
    required property string sender
    required property Theme colors
    readonly property var parts: splitBlocks(sourceText)
    readonly property bool hasBlocks: parts.some(part => part.label !== "")
    readonly property var links: sender === "Kore" ? sourceLinks(sourceText) : []
    signal sourceRequested(string address)
    spacing: 8

    function sourceLinks(source) {
        const marker = "\n\nFuentes web:\n"
        const start = source.lastIndexOf(marker)
        if (start < 0) return []
        const lines = source.slice(start + marker.length).split("\n")
        const urls = []
        for (let n = 0; n < lines.length; n += 2) {
            if (!lines[n].startsWith("[" + (urls.length + 1) + "] ")
                    || !/^https?:\/\/[^\s<>"\\]+$/i.test(lines[n + 1])) return []
            urls.push(lines[n + 1])
        }
        return urls
    }

    function linkedText(text) {
        // Escape all provider text. Only local numeric indices become link targets.
        return text.split("\n").map(line => {
            const safe = line.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            const index = links.indexOf(line)
            if (index >= 0) return '<a href="' + index + '">' + safe + '</a>'
            return safe.replace(/\[(\d+)\]/g, (match, n) =>
                links[n - 1] ? '<a href="' + (n - 1) + '">' + match + '</a>' : match)
        }).join("<br>")
    }

    // Only interpret Markdown fences. Keep the contents, including HTML, as plain text.
    function splitBlocks(source) {
        const result = []
        let fence = ""
        let label = ""
        let lines = []
        function flush() {
            const text = lines.join("\n")
            if (text.length && (fence || text.trim()))
                result.push({label, text: fence ? text : text.replace(/^\n+|\n+$/g, "")})
            lines = []
        }
        for (const line of source.split(/\r?\n/)) {
            const marker = /^[ \t]*(`{3,}|~{3,})(.*)$/.exec(line)
            if (!fence && marker && !(marker[1][0] === "`" && marker[2].includes("`"))) {
                flush()
                fence = marker[1]
                label = marker[2].trim().split(/\s+/)[0] || "Texto"
            } else if (fence && marker && marker[1].startsWith(fence) && !marker[2].trim()) {
                flush()
                fence = ""
                label = ""
            } else {
                lines.push(line)
            }
        }
        flush()
        return result.length ? result : [{label: "", text: source}]
    }

    Repeater {
        model: root.parts
        delegate: NeonPanel {
            id: part
            required property var modelData
            readonly property bool isBlock: modelData.label !== ""
            readonly property int inset: isBlock ? 10 : 0
            width: root.width
            implicitHeight: section.implicitHeight + 2 * inset
            color: isBlock ? root.colors.background : "transparent"
            cut: 8
            borderColor: isBlock ? root.colors.border : "transparent"
            Column {
                id: section
                x: part.inset
                y: part.inset
                width: part.width - 2 * part.inset
                spacing: 8
                RowLayout {
                    visible: part.isBlock
                    width: parent.width
                    Label {
                        Layout.fillWidth: true
                        text: part.modelData.label
                        textFormat: Text.PlainText
                        color: root.colors.accent
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    CopyButton {
                        caption: "Copiar bloque"
                        value: part.modelData.text
                        Accessible.name: "Copiar bloque de " + part.modelData.label
                    }
                }
                TextEdit {
                    width: parent.width
                    readonly property bool linked: !part.isBlock && root.links.length > 0
                    text: linked ? root.linkedText(part.modelData.text) : part.modelData.text
                    textFormat: linked ? TextEdit.RichText : TextEdit.PlainText
                    palette.link: root.colors.accent
                    onLinkActivated: function(index) {
                        if (linked && root.links[index]) root.sourceRequested(root.links[index])
                    }
                    font.family: part.isBlock ? root.colors.mono : Qt.application.font.family
                    color: root.colors.text
                    wrapMode: TextEdit.Wrap
                    readOnly: true
                    selectByMouse: true
                    selectByKeyboard: true
                    Accessible.name: part.isBlock ? "Bloque de " + part.modelData.label : root.sender + " mensaje"
                }
            }
        }
    }
}
