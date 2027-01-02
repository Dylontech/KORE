import assert from "node:assert/strict"
import { mkdtempSync, mkdirSync, rmSync } from "node:fs"
import http from "node:http"
import Module, { createRequire } from "node:module"
import { tmpdir } from "node:os"
import path from "node:path"
import { beforeEach, after, test } from "node:test"

const root = mkdtempSync(path.join(tmpdir(), "kore-"))
mkdirSync(path.join(root, "kore"))
process.env.XDG_RUNTIME_DIR = root
let received = [], reply = { ok: true, message: "Guardada" }, status = 200
const server = http.createServer((request, response) => {
    let body = ""
    request.on("data", piece => body += piece).on("end", () => {
        received.push({ url: request.url, body: JSON.parse(body) })
        response.writeHead(status).end(JSON.stringify(reply))
    })
})
await new Promise(ready => server.listen(path.join(root, "kore", "kored.sock"), ready))
after(() => { server.close(); rmSync(root, { recursive: true }) })

const file = fsPath => ({ scheme: "file", fsPath, toString: () => "file://" + fsPath })
const faro = { name: "Faro", uri: file("/p/Faro") }, otro = { name: "Otro", uri: file("/p/Otro") }
const problem = (line, severity, message, source) => ({ range: { start: { line } }, severity, message, source })
let shown, commands, provider, diagnostics, choose, dirty
const vscode = {
    languages: {
        getDiagnostics: () => diagnostics,
        registerCodeActionsProvider: (_selector, value) => { provider = value }
    },
    workspace: {
        getWorkspaceFolder: uri => [faro, otro].find(folder => uri.fsPath.startsWith(folder.uri.fsPath + "/")),
        openTextDocument: async () => ({ isDirty: dirty, lineCount: 9, lineAt: () => ({ text: "  print(x)  " }) })
    },
    window: {
        activeTextEditor: { document: { uri: file("/p/Faro/b.py") } },
        showQuickPick: async (items, options) => choose(items, options),
        showInformationMessage: text => shown.push(["info", text]), showErrorMessage: text => shown.push(["error", text])
    },
    commands: { registerCommand: (name, work) => { commands[name] = work } },
    CodeAction: class { constructor(title, kind) { Object.assign(this, { title, kind }) } },
    CodeActionKind: { QuickFix: "quickfix" }
}
const load = Module._load
Module._load = (name, ...rest) => name === "vscode" ? vscode : load(name, ...rest)
const { activate } = createRequire(import.meta.url)("./extension/extension.js")

beforeEach(() => {
    received = []; shown = []; commands = {}; dirty = false; status = 200; reply = { ok: true, message: "Guardada" }
    diagnostics = [[file("/p/Faro/a.py"), [problem(0, 0, "Otro error")]],
        [file("/p/Faro/b.py"), [problem(4, 1, "Aviso", "Ruff"), problem(1, 0, "No definido\ndetalle", "Pylance")]],
        [file("/fuera/c.py"), [problem(0, 0, "Ajeno")]], [{ scheme: "git", fsPath: "/p/Faro/b.py" }, [problem(0, 0, "Versión vieja")]]]
    choose = items => items.filter(item => item.picked)
    activate({ subscriptions: [] })
})

test("sends only what is picked, with the errors of the open file already marked", async () => {
    let labels
    choose = items => { labels = items.map(item => item.description); return items.filter(item => item.picked) }
    await commands["kore.sendProblems"]()
    assert.deepEqual(labels, ["b.py:2", "b.py:5", "a.py:1"])
    assert.deepEqual(received, [{ url: "/v1/problems", body: { project: "/p/Faro", problems: [
        { path: "b.py", line: 2, severity: "error", message: "No definido\ndetalle", source: "Pylance", code: "print(x)" }] } }])
    assert.deepEqual(shown, [["info", "Guardada"]])
})

test("sends nothing when the user closes the list or there is nothing to send", async () => {
    choose = () => undefined
    await commands["kore.sendProblems"]()
    assert.deepEqual([received, shown], [[], []])
    diagnostics = []
    await commands["kore.sendProblems"]()
    assert.match(shown[0][1], /ningún problema/)
    assert.equal(received.length, 0)
})

test("asks for the project when there are several", async () => {
    diagnostics.push([file("/p/Otro/d.py"), [problem(0, 0, "Aquí")]])
    choose = (items, options) => options.canPickMany ? items : items.find(item => item.label === "Otro")
    await commands["kore.sendProblems"]()
    assert.equal(received[0].body.project, "/p/Otro")
    assert.deepEqual(received[0].body.problems.map(item => item.path), ["d.py"])
})

test("unsaved files and too many problems are explained", async () => {
    dirty = true
    await commands["kore.sendProblems"]()
    dirty = false
    diagnostics = [[file("/p/Faro/b.py"), Array.from({ length: 21 }, (_, i) => problem(i, 0, "x"))]]
    choose = items => { assert.equal(items.filter(item => item.picked).length, 20); return items }
    await commands["kore.sendProblems"]()
    assert.match(shown[0][1], /Guarda b\.py/)
    assert.match(shown[1][1], /20 problemas como máximo/)
    assert.equal(received.length, 0)
})

test("the quick fix sends the problems under the cursor", async () => {
    const uri = file("/p/Faro/a.py"), found = [problem(0, 0, "Otro error")]
    const [action] = provider.provideCodeActions({ uri }, null, { diagnostics: found })
    await commands[action.command.command](...action.command.arguments)
    assert.equal(received[0].body.problems[0].message, "Otro error")
    assert.deepEqual(provider.provideCodeActions({ uri }, null, { diagnostics: [] }), [])
    assert.deepEqual(provider.provideCodeActions({ uri: file("/fuera/c.py") }, null, { diagnostics: found }), [])
})

test("the errors of Kore reach the user", async () => {
    status = 409; reply = { ok: false, error: { message: "Haz commit" } }
    await commands["kore.sendProblems"]()
    status = 404; reply = { ok: false }
    await commands["kore.sendProblems"]()
    process.env.XDG_RUNTIME_DIR = "/no-existe"
    await commands["kore.sendProblems"]()
    process.env.XDG_RUNTIME_DIR = root
    assert.deepEqual(shown.map(([kind]) => kind), ["error", "error", "error"])
    assert.match(shown[0][1], /Haz commit/)
    assert.match(shown[1][1], /Actualiza Kore/)
    assert.match(shown[2][1], /kored/)
})
