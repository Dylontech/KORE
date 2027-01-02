// Sends to Kore only the problems that the user picks. It talks to the local service, never to the network.
"use strict"
const http = require("node:http")
const path = require("node:path")
const vscode = require("vscode")

const LIMIT = 20
const SEVERITIES = ["error", "warning", "info", "hint"]  // By the numbers of vscode.DiagnosticSeverity.
const ICONS = ["$(error)", "$(warning)", "$(info)", "$(lightbulb)"]

function post(payload) {
    return new Promise((resolve, reject) => {
        const offline = () => reject(new Error("Kore no responde. Comprueba que el servicio kored esté en marcha."))
        if (!process.env.XDG_RUNTIME_DIR) return offline()
        const body = Buffer.from(JSON.stringify(payload))
        const request = http.request({
            socketPath: path.join(process.env.XDG_RUNTIME_DIR, "kore", "kored.sock"), path: "/v1/problems", method: "POST",
            headers: { host: "kore", "content-type": "application/json", "content-length": body.length }, timeout: 30000
        }, response => {
            const pieces = []
            response.on("data", piece => pieces.push(piece))
            response.on("error", offline)
            response.on("end", () => {
                if (response.statusCode === 404) return reject(new Error("Actualiza Kore: esta versión no recibe problemas."))
                try {
                    const data = JSON.parse(Buffer.concat(pieces).toString())
                    data.ok ? resolve(data.message) : reject(new Error(data.error.message))
                } catch { offline() }
            })
        })
        request.on("timeout", () => request.destroy())
        request.on("error", offline)
        request.end(body)
    })
}

async function send(folder, chosen) {
    const problems = []
    for (const { uri, diagnostic } of chosen) {
        const document = await vscode.workspace.openTextDocument(uri)
        const name = path.relative(folder.uri.fsPath, uri.fsPath)
        if (document.isDirty) throw new Error(`Guarda ${name} y haz commit: Claude trabaja desde el último commit.`)
        const line = diagnostic.range.start.line
        problems.push({
            path: name, line: line + 1, severity: SEVERITIES[diagnostic.severity], message: diagnostic.message.slice(0, 2000),
            source: (diagnostic.source || "").slice(0, 100), code: line < document.lineCount ? document.lineAt(line).text.trim().slice(0, 200) : ""
        })
    }
    return post({ project: folder.uri.fsPath, problems })
}

async function attempt(work) {
    try {
        const message = await work()
        if (message) vscode.window.showInformationMessage(message)
    } catch (error) {
        vscode.window.showErrorMessage(`Kore: ${error.message}`)
    }
}

function found() {
    return vscode.languages.getDiagnostics().flatMap(([uri, diagnostics]) => {
        const folder = uri.scheme === "file" && vscode.workspace.getWorkspaceFolder(uri)
        return folder ? diagnostics.map(diagnostic => ({ uri, diagnostic, folder })) : []
    })
}

async function pick() {
    const active = vscode.window.activeTextEditor?.document.uri
    const current = uri => uri.toString() === active?.toString()
    let all = found()
    if (!all.length) return "VS Code no señala ningún problema en este proyecto."
    const folders = [...new Map(all.map(item => [item.folder.uri.toString(), item.folder])).values()]
    let folder = folders[0]
    if (folders.length > 1) {
        const choice = await vscode.window.showQuickPick(folders.map(folder => ({ label: folder.name, folder })), { title: "¿De qué proyecto?" })
        if (!choice) return
        folder = choice.folder
    }
    all = all.filter(item => item.folder.uri.toString() === folder.uri.toString())
        .sort((a, b) => current(b.uri) - current(a.uri) || a.diagnostic.severity - b.diagnostic.severity
            || a.uri.fsPath.localeCompare(b.uri.fsPath) || a.diagnostic.range.start.line - b.diagnostic.range.start.line)
    let marked = 0
    const chosen = await vscode.window.showQuickPick(all.map(item => ({
        label: `${ICONS[item.diagnostic.severity]} ${item.diagnostic.message.split("\n")[0]}`,
        description: `${path.relative(folder.uri.fsPath, item.uri.fsPath)}:${item.diagnostic.range.start.line + 1}`,
        picked: current(item.uri) && item.diagnostic.severity === 0 && marked++ < LIMIT, item
    })), { canPickMany: true, matchOnDescription: true, title: "Problemas para Claude", placeHolder: "Kore guardará la tarea. Claude no empieza hasta que lo autorices en Kore." })
    if (!chosen?.length) return
    if (chosen.length > LIMIT) throw new Error(`Elige ${LIMIT} problemas como máximo.`)
    return send(folder, chosen.map(choice => choice.item))
}

const quickFix = {
    provideCodeActions(document, _range, context) {
        const folder = document.uri.scheme === "file" && vscode.workspace.getWorkspaceFolder(document.uri)
        if (!folder || !context.diagnostics.length) return []
        const action = new vscode.CodeAction("Encargar a Claude con Kore", vscode.CodeActionKind.QuickFix)
        action.diagnostics = [...context.diagnostics]
        action.command = { command: "kore.sendThese", title: action.title, arguments: [folder, document.uri, action.diagnostics.slice(0, LIMIT)] }
        return [action]
    }
}

function activate(context) {
    context.subscriptions.push(
        vscode.commands.registerCommand("kore.sendProblems", () => attempt(pick)),
        vscode.commands.registerCommand("kore.sendThese", (folder, uri, diagnostics) =>
            attempt(() => send(folder, diagnostics.map(diagnostic => ({ uri, diagnostic }))))),
        vscode.languages.registerCodeActionsProvider({ scheme: "file" }, quickFix, { providedCodeActionKinds: [vscode.CodeActionKind.QuickFix] }))
}

module.exports = { activate }
