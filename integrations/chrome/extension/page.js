// Runs inside a page only while Kore obeys an order, apart from the page's own code.
globalThis.__kore ??= (() => {
    const plain = text => (text || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^\p{L}\p{N}+]+/gu, " ").trim()
    const clean = text => (text || "").replace(/\s+/g, " ").trim().slice(0, 80)
    const kept = new Map()
    const site = location.hostname.replace(/^www\./, "")
    const CLICKABLE = "a[href],button,summary,label,[onclick],[role=button],[role=link],[role=menuitem],[role=tab],[role=option],"
        + "[role=checkbox],[role=radio],[role=switch],input[type=submit],input[type=button],input[type=checkbox],input[type=radio],[tabindex='0']"
    const FIELD = "input:not([type]),input[type=text],input[type=search],input[type=email],input[type=url],input[type=tel],textarea,[contenteditable=''],[contenteditable=true]"

    function visible(item) {
        const box = item.getBoundingClientRect()
        if (box.width < 2 || box.height < 2 || item.disabled || item.closest("[aria-hidden=true],[inert]")) return false
        return item.checkVisibility({checkOpacity: false, checkVisibilityCSS: true})
    }
    function inView(item) {
        const box = item.getBoundingClientRect()
        return box.bottom > 0 && box.right > 0 && box.top < innerHeight && box.left < innerWidth
    }
    function names(item) {
        const pointed = (item.getAttribute("aria-labelledby") || "").split(" ").map(id => id && document.getElementById(id)?.innerText)
        return [item.getAttribute("aria-label"), ...pointed, item.innerText, item.title, item.tagName === "INPUT" && item.type !== "password" && item.value,
                item.querySelector?.("img[alt]")?.alt, item.labels?.[0]?.innerText, item.placeholder].filter(Boolean)
    }
    function score(item, wanted) {
        let best = 0
        for (const name of names(item)) {
            const text = plain(name).slice(0, 300)
            const padded = ` ${text} `
            const value = text === wanted ? 100 : padded.startsWith(` ${wanted} `) ? 80 : padded.includes(` ${wanted} `) ? 65
                : wanted.split(" ").every(word => padded.includes(` ${word} `)) ? 45 : 0
            if (value) best = Math.max(best, value - Math.min(15, (text.length - wanted.length) / 10))
        }
        return best && best + (inView(item) ? 8 : 0)
    }
    function keep(item, label, points) {
        const token = crypto.randomUUID()
        kept.clear()
        kept.set(token, {item, label: clean(label)})
        return {token, label: clean(label), score: points}
    }
    function best(items, wanted) {
        let found = null
        for (const item of items) {
            if (!visible(item)) continue
            const points = score(item, wanted)
            if (points > (found?.points || 0)) found = {item, points}
        }
        return found
    }

    function results() {
        const seen = new Set()
        const rows = []
        const add = (link, key, label) => {
            if (!key || seen.has(key) || !label || !visible(link)) return
            seen.add(key)
            rows.push({item: link, label})
        }
        if (site.endsWith("youtube.com")) {
            for (const link of document.querySelectorAll("a[href*='/watch?v=']")) {
                if (link.closest("ytd-ad-slot-renderer,ytd-in-feed-ad-layout-renderer")) continue
                const label = clean(link.title || link.innerText)
                if (/[^\d:\s.]/.test(label) && (link.title || link.id.startsWith("video-title") || link.closest("h3")))
                    add(link, new URL(link.href).searchParams.get("v"), label)
            }
        } else if (site === "netflix.com") {
            for (const link of document.querySelectorAll("a[href*='/watch/']"))
                add(link, new URL(link.href).pathname, clean(link.getAttribute("aria-label") || link.innerText || link.querySelector("img[alt]")?.alt))
        } else {
            const root = document.querySelector("#search,main,[role=main]") || document
            for (const link of root.querySelectorAll("a[href]"))
                if (link.querySelector("h1,h2,h3") || link.closest("h1,h2,h3")) add(link, link.href, clean(link.innerText || link.getAttribute("aria-label")))
        }
        return rows
    }
    function video() {
        const area = item => item.clientWidth * item.clientHeight
        return [...document.querySelectorAll("video")].filter(item => item.readyState > 0 || item.currentSrc || item.srcObject).sort((a, b) => area(b) - area(a))[0]
    }
    const editable = item => item?.matches?.(FIELD) && !item.readOnly && !item.disabled && !/^(cc-|one-time-code|.*password)/.test(item.autocomplete || "")
    const searching = item => item.type === "search" || item.getAttribute("role") === "searchbox" || !!item.closest("[role=search]")
        || /^(q|s|query|search|search_query|k)$/.test(item.name || "") || /\b(busca|buscar|buscador|search)\b/.test(names(item).map(plain).join(" "))

    // What an order would touch, without changing anything.
    function find({op, text, number}) {
        if (op === "scroll") return window === top ? {label: clean(document.title), score: 1} : null
        if (op === "skip") {
            const known = document.querySelector("[data-uia='player-skip-intro'],[data-uia='player-skip-recap'],.ytp-skip-ad-button,.ytp-ad-skip-button-modern")
            if (number !== 1 && known && visible(known)) return keep(known, names(known)[0] || "Saltar", 100)
            const next = document.querySelector("[data-uia='next-episode-seamless-button'],[data-uia='control-next'],.ytp-next-button")
            if (number === 1 && next && visible(next)) return keep(next, names(next)[0] || "Siguiente", 100)
            const words = number === 1 ? ["siguiente episodio", "proximo episodio", "next episode"]
                : ["omitir intro", "saltar intro", "omitir introduccion", "saltar introduccion", "omitir resumen", "skip intro", "skip recap", "omitir", "skip"]
            for (const word of words) {
                const found = best(document.querySelectorAll(CLICKABLE), word)
                if (found?.points >= 60) return keep(found.item, names(found.item)[0], found.points)
            }
            return null
        }
        if (op === "result") {
            const row = results()[number - 1]
            return row ? keep(row.item, row.label, 50) : null
        }
        if (op === "type") {
            const fields = [...document.querySelectorAll(FIELD)].filter(item => editable(item) && visible(item))
            const search = fields.find(searching)
            const field = number === 1 ? search : editable(document.activeElement) ? document.activeElement : search || fields[0]
            return field ? keep(field, names(field).find(name => name !== field.value) || "campo de texto", field === search ? 60 : 50) : {error: "no_field"}
        }
        const found = best(document.querySelectorAll(CLICKABLE), plain(text))
        if (!found) return null
        const shown = names(found.item)
        return keep(found.item, shown.find(name => plain(name) === plain(text)) || shown[0], found.points)
    }

    function write(field, text) {
        field.focus()
        if (field.isContentEditable) {
            document.execCommand("selectAll")
            document.execCommand("insertText", false, text)
        } else {
            // Frameworks replace the setter of the element, so the original one is used.
            Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field), "value").set.call(field, text)
            field.dispatchEvent(new InputEvent("input", {bubbles: true, data: text, inputType: "insertText"}))
            field.dispatchEvent(new Event("change", {bubbles: true}))
        }
    }
    function enter(field) {
        const key = {key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true}
        const free = field.dispatchEvent(new KeyboardEvent("keydown", key))
        field.dispatchEvent(new KeyboardEvent("keyup", key))
        if (free && field.form) field.form.requestSubmit()
    }

    async function act({op, text, number, token}) {
        if (op === "scroll") {
            const step = innerHeight * 0.8
            const inner = [...document.querySelectorAll("*")].filter(item => item.scrollHeight > item.clientHeight + 50 && item.clientHeight > innerHeight / 2
                && /auto|scroll/.test(getComputedStyle(item).overflowY)).sort((a, b) => b.clientHeight - a.clientHeight)[0]
            const page = document.scrollingElement
            const area = page.scrollHeight > innerHeight + 50 || !inner ? page : inner
            if (Math.abs(number) === 2) area.scrollTo({top: number > 0 ? area.scrollHeight : 0})
            else area.scrollBy({top: number * step, behavior: "smooth"})
            return {score: 1}
        }
        if (["play", "pause", "seek"].includes(op)) {
            const item = video()
            if (!item) return {error: "no_video"}
            if (op === "seek") item.currentTime = Math.max(0, item.currentTime + number)
            else if (op === "pause") item.pause()
            else {
                // In a tab behind others it may take a while to say that it plays.
                const late = new Promise(done => setTimeout(done, 1500))
                try { await Promise.race([item.play(), late]) } catch { return {error: "no_play"} }
                if (item.paused) return {error: "no_play"}
            }
            return {score: 1}
        }
        const chosen = kept.get(token)
        if (!chosen?.item.isConnected || !visible(chosen.item)) return {error: "changed"}
        const {item} = chosen
        if (op === "type") {
            write(item, text)
            if (searching(item)) enter(item)  // Only a search is sent: anything else waits for the user.
        } else {
            // The text may have changed while the user was deciding.
            const still = op === "result" || op === "skip" || names(item).some(name => clean(name) === chosen.label)
            if (!still) return {error: "changed"}
            item.scrollIntoView({block: "center"})
            item.focus?.()
            item.click()
        }
        return {score: 1}
    }

    return {
        find, act,
        video: () => video() ? {score: video().clientWidth} : null,
        first() {
            const gate = [...document.querySelectorAll("[data-uia='profile-link'],a.profile-link")].filter(visible)
            if (site === "netflix.com" && gate.length) return {profiles: gate.map(item => clean(item.innerText)).filter(Boolean).slice(0, 8)}
            const row = results()[0]
            return row ? {url: row.item.href, label: row.label} : null
        }
    }
})()
