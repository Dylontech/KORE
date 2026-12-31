.pragma library

// Rain of characters that leaves a K behind. Everything depends only on the time, without drawing.
var formed = 1.3  // Seconds until the K is complete.
var glyphs = "01KORE<>/\\+*#=%$&"
var letter = [
    "##...##",
    "##..##.",
    "##.##..",
    "####...",
    "##.##..",
    "##..##.",
    "##...##"
]

// A cell is twice as tall as wide, so each dot of the letter takes two columns per row.
function create(columns, rows, random) {
    const size = Math.max(1, Math.floor(Math.min(columns * 0.7 / 14, rows * 0.6 / 7)))
    const drops = []
    for (let i = 0; i < columns; ++i) {
        const delay = random() * 0.5, end = 0.8 + random() * 0.45
        drops.push({delay, speed: rows / (end - delay), tail: rows * (0.2 + random() * 0.25), seed: Math.floor(random() * 9973)})
    }
    return {columns, rows, size, drops, left: Math.floor((columns - 14 * size) / 2), top: Math.floor((rows - 7 * size) / 2)}
}
function inside(rain, column, row) {
    const x = Math.floor((column - rain.left) / (2 * rain.size)), y = Math.floor((row - rain.top) / rain.size)
    return letter[y] !== undefined && letter[y][x] === "#"
}
// Three layers of text of the same size: what falls, its first characters, and the K.
function frame(rain, seconds) {
    const tail = [], heads = [], solid = []
    for (let row = 0; row < rain.rows; ++row) {
        let a = "", b = "", c = ""
        for (let column = 0; column < rain.columns; ++column) {
            const drop = rain.drops[column]
            const behind = (seconds - drop.delay) * drop.speed - row  // Rows since the drop passed.
            const lit = behind >= 0 && inside(rain, column, row)
            // The rain keeps changing; the K changes slowly.
            const turn = Math.floor(seconds * (lit ? 3 : 12) + drop.seed + row * 7)
            const glyph = glyphs[(turn * 31 + row * 17 + drop.seed) % glyphs.length]
            const head = !lit && behind >= 0 && behind < 1
            a += !lit && !head && behind >= 0 && behind < drop.tail ? glyph : " "
            b += head ? glyph : " "
            c += lit ? glyph : " "
        }
        tail.push(a)
        heads.push(b)
        solid.push(c)
    }
    return {tail, heads, solid}
}
