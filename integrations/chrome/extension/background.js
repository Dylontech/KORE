// Orders come only from the program of Kore on this computer. Pages cannot send messages here.
let port = null
let focusedAt = 0
const startedAt = Date.now()  // A tab may open Chrome, and be older than this.
const created = new Map()  // When each tab was opened, by its number.

function connect() {
    if (port) return
    const current = chrome.runtime.connectNative("com.kore.browser")
    port = current
    current.onMessage.addListener(async ({id, ...order}) => {
        let answer
        try { answer = await obey(order) } catch (error) { answer = {error: typeof error === "string" ? error : "blocked"} }
        try { current.postMessage({id, ...answer}) } catch { /* Kore is gone. */ }
    })
    current.onDisconnect.addListener(() => {
        void chrome.runtime.lastError  // Kore may not be installed yet.
        if (port === current) port = null
    })
}
chrome.runtime.onStartup.addListener(connect)
chrome.runtime.onInstalled.addListener(connect)
chrome.alarms.create("connect", {periodInMinutes: 0.5})
chrome.alarms.onAlarm.addListener(connect)
chrome.windows.onFocusChanged.addListener(id => { if (id !== chrome.windows.WINDOW_ID_NONE) focusedAt = Date.now() })
chrome.tabs.onCreated.addListener(tab => created.set(tab.id, Date.now()))
chrome.tabs.onRemoved.addListener(id => created.delete(id))
connect()

const plain = text => (text || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()
const host = tab => { try { return new URL(tab.pendingUrl || tab.url).hostname.replace(/^www\./, "") } catch { return "" } }
const summary = tab => ({id: tab.id, url: tab.url || "", title: tab.title || ""})

async function tabs() {
    const found = await chrome.tabs.query({windowType: "normal"})
    return found.sort((a, b) => (b.lastAccessed || 0) - (a.lastAccessed || 0))
}
async function active() {
    const window = await chrome.windows.getLastFocused({windowTypes: ["normal"]}).catch(() => null)
    const [tab] = window ? await chrome.tabs.query({active: true, windowId: window.id}) : []
    if (!tab) throw "no_tab"
    return tab
}
async function pick(where) {
    if (!where) return active()
    const all = await tabs()
    const found = where.host && (all.find(tab => host(tab) === where.host) || all.find(tab => host(tab).endsWith("." + where.host)))
        || all.find(tab => plain(tab.title).includes(where.words) || host(tab).includes(where.words))
    if (!found) throw "no_tab"
    return found
}

// Runs one function of page.js in every frame and returns the best answer.
async function inPage(tab, name, args, frame) {
    const target = frame === undefined ? {tabId: tab.id, allFrames: true} : {tabId: tab.id, frameIds: [frame]}
    let results
    try {
        await chrome.scripting.executeScript({target, files: ["page.js"]})
        results = await chrome.scripting.executeScript({target, func: (name, args) => globalThis.__kore[name](args), args: [name, args]})
    } catch { throw "blocked" }
    const found = results.filter(item => item.result && !item.result.error).sort((a, b) => (b.result.score || 0) - (a.result.score || 0))
    if (found.length) return {...found[0].result, frame: found[0].frameId}
    throw results.find(item => item.result?.error)?.result.error || "no_match"
}

// A video may be playing in another tab.
async function withVideo(where) {
    const all = where ? [await pick(where)] : [await active(), ...(await tabs()).sort((a, b) => b.audible - a.audible).slice(0, 6)]
    let failure = "no_video"
    for (const tab of all) {
        if (tab.discarded) continue
        try { return [tab, await inPage(tab, "video", {})] } catch (error) { if (all.length === 1) failure = error }
    }
    throw failure === "no_match" ? "no_video" : failure
}

const PAGE = new Set(["click", "result", "type", "scroll", "skip"])
const VIDEO = new Set(["play", "pause", "seek"])

async function prepare(order) {
    if (order.op === "new" || order.op === "reopen") return {tab: null, label: ""}
    if (VIDEO.has(order.op)) {
        const [tab, found] = await withVideo(order.where)
        return {tab: summary(tab), frame: found.frame, label: tab.title || ""}
    }
    if (order.op === "next" || order.op === "previous") {
        const row = await chrome.tabs.query({windowId: (await active()).windowId})
        const at = row.findIndex(tab => tab.active) + (order.op === "next" ? 1 : -1)
        const tab = row[(at + row.length) % row.length]
        return {tab: summary(tab), label: tab.title || ""}
    }
    const tab = await pick(order.where)
    if (!PAGE.has(order.op)) return {tab: summary(tab), label: tab.title || ""}
    const found = await inPage(tab, "find", {op: order.op, text: order.text, number: order.number})
    return {tab: summary(tab), frame: found.frame, label: found.label, token: found.token}
}

async function show(tab) {
    await chrome.tabs.update(tab.id, {active: true})
    await chrome.windows.update(tab.windowId, {focused: true})
}

// The buttons of Chrome skip the pages that were left without a real click, like those Kore leaves.
async function travel(tab, step) {
    const target = {tabId: tab.id}
    try {
        const [{result}] = await chrome.scripting.executeScript({
            target, args: [step], func: step => history.length > 1 && (setTimeout(() => history.go(step)), true)})
        if (result) return
    } catch {
        await (step < 0 ? chrome.tabs.goBack : chrome.tabs.goForward)(tab.id).catch(() => { throw "no_history" })
        return
    }
    throw "no_history"
}

async function run(order) {
    if (order.op === "new") { await chrome.tabs.create({}); return {} }
    if (order.op === "reopen") {
        const [last] = await chrome.sessions.getRecentlyClosed({maxResults: 1})
        if (!last) throw "no_closed"
        await chrome.sessions.restore()
        return {}
    }
    const tab = await chrome.tabs.get(order.tab).catch(() => { throw "changed" })
    // What was reviewed is what gets changed.
    if ((PAGE.has(order.op) || order.op === "close") && (tab.url || "") !== order.url) throw "changed"
    switch (order.op) {
    case "close": await chrome.tabs.remove(tab.id); return {}
    case "show": case "next": case "previous": await show(tab); return {}
    case "back": await travel(tab, -1); return {}
    case "forward": await travel(tab, 1); return {}
    case "reload": await chrome.tabs.reload(tab.id); return {}
    case "mute": case "unmute": await chrome.tabs.update(tab.id, {muted: order.op === "mute"}); return {}
    case "seek":
        // Netflix fails if its video is moved directly.
        if (host(tab) === "netflix.com") {
            const [done] = await chrome.scripting.executeScript({
                target: {tabId: tab.id, frameIds: [order.frame]}, world: "MAIN", args: [order.number],
                func: seconds => {
                    try {
                        const players = netflix.appContext.state.playerApp.getAPI().videoPlayer
                        const ids = players.getAllPlayerSessionIds()
                        const player = players.getVideoPlayerBySessionId(ids.find(id => id.includes("watch")) || ids[0])
                        player.seek(Math.max(0, player.getCurrentTime() + seconds * 1000))
                        return true
                    } catch { return false }
                }})
            if (!done.result) throw "no_video"
            return {}
        }
    }
    return inPage(tab, "act", {op: order.op, text: order.text, number: order.number, token: order.token}, order.frame)
        .catch(error => { throw error === "no_match" ? "changed" : error })  // The page was leaving.
}

// The first result of a search that Kore has just opened.
async function playFirst(order) {
    const limit = Date.now() + 18000
    let failure = "no_result"
    while (Date.now() < limit) {
        const tab = await chrome.tabs.get(order.tab).catch(() => { throw "changed" })
        if (tab.status === "complete" && host(tab) === order.host) {
            try {
                const first = await inPage(tab, "first", {}, 0)
                if (first.profiles) return {error: "profiles", names: first.profiles}
                await chrome.tabs.update(tab.id, {url: first.url})
                return {label: first.label}
            } catch (error) { failure = error === "no_match" ? "no_result" : error }
        }
        await new Promise(done => setTimeout(done, 500))
    }
    throw failure
}

async function obey(order) {
    switch (order.do) {
    case "status": {
        const window = await chrome.windows.getLastFocused().catch(() => null)
        return {focused: window?.focused ? Date.now() : focusedAt}
    }
    case "prepare": return prepare(order)
    case "run": return run(order)
    case "opened": {
        const recent = (await tabs()).filter(tab => host(tab) === order.host && Date.now() - (created.get(tab.id) || startedAt) < 30000)
        const tab = recent.find(tab => (tab.pendingUrl || tab.url) === order.url) || recent[0]
        if (!tab) throw "no_tab"
        return {tab: summary(tab)}
    }
    case "play_first": return playFirst(order)
    }
    throw "unknown"
}
