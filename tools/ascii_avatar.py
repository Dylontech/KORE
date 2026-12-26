"""Turn the front reference of Kore into the text layers that the panel draws.

Usage: python tools/ascii_avatar.py "2D/kore frontal.png" ui/quickshell/KoreArt.js
Needs ImageMagick. Run it only when the reference changes; the panel uses the output."""
import json
import subprocess
import sys
from pathlib import Path

COLS, ROWS = 88, 64
CELL = 3.4  # Pixels of the reference per column; a character is twice as tall as wide.
LEFT, TOP = 477, 2
RAMP = ".:-=+*#%@"
LAYERS = ("base", "light", "neon", "phones")

# The conversion cannot resolve the face at this size, so its features are drawn by hand:
# (row, column, text, layer). A space keeps the cell and «_» leaves it dark.
FACE = [
    (21, 30, "#############", "base"), (21, 46, "#############", "base"),
    (22, 30, "#           ####", "base"),
    (23, 30, "#           #", "base"),
    (24, 30, "#           #", "base"),
    *((y, 46, "#           #", "base") for y in (22, 23, 24)),
    (23, 43, "%%%", "light"), (24, 43, "%%%", "light"), (25, 42, "%%%%%", "light"),
    (25, 31, "###########", "base"), (25, 47, "###########", "base"),
    (27, 44, "_", "base"),
]
SKIN = [(y, x, "%" * 11, "light") for y in (22, 23, 24) for x in (31, 47)]
LIPS = [(28, 40, "%%%%%%%%%", "light"), (29, 40, "%%%%%%%%%", "light"),
        (30, 41, "%%%%%%%", "light")]
# Parts that change. Each one covers its whole region.
REGIONS = {
    "eyes": {(y, x) for y in (22, 23, 24) for x in (*range(31, 42), *range(47, 58))},
    "mouth": {(y, x) for y in (28, 29) for x in range(40, 49)} | {(30, x) for x in range(41, 48)},
}
PARTS = {
    "eyesOpen": ("eyes", SKIN + [patch for x in (32, 48) for patch in (
        (22, x, "_________", "base"), (22, x + 2, "$$$$$", "neon"),
        (23, x, "@@     @@", "light"), (23, x + 2, "$$_$$", "neon"),
        (24, x + 2, "_$$$_", "neon"))]),
    "eyesClosed": ("eyes", SKIN + [patch for x in (32, 48) for patch in (
        (23, x, "_       _", "base"), (24, x + 1, "_______", "base"))]),
    "mouthClosed": ("mouth", [*LIPS, (28, 41, "'     '", "light"), (29, 42, '"""""', "light")]),
    "mouthOpen": ("mouth", [*LIPS, (29, 42, "_____", "base"), (30, 43, "___", "base")]),
}


def pixels(path: str) -> list[list[tuple[float, float, float]]]:
    """Average color of each cell, 0 to 1."""
    crop = f"{round(COLS * CELL)}x{round(ROWS * CELL * 2)}+{LEFT}+{TOP}"
    raw = subprocess.check_output(
        ["magick", path, "-crop", crop, "+repage", "-filter", "Box",
         "-resize", f"{COLS}x{ROWS}!", "-depth", "8", "rgb:-"])
    assert len(raw) == COLS * ROWS * 3
    cells = [tuple(value / 255 for value in raw[i:i + 3]) for i in range(0, len(raw), 3)]
    return [cells[i:i + COLS] for i in range(0, len(cells), COLS)]


def background(image) -> set[tuple[int, int]]:
    """White cells connected to the border. The shirt is white too, but enclosed."""
    found = set()
    pending = [(y, x) for y in range(ROWS) for x in range(COLS)
               if y == 0 or x in (0, COLS - 1)]
    while pending:
        y, x = pending.pop()
        if (y, x) in found or not (0 <= y < ROWS and 0 <= x < COLS) or min(image[y][x]) < 0.8:
            continue
        found.add((y, x))
        pending += [(y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)]
    return found


def convert(image) -> dict[str, list[list[str]]]:
    layers = {name: [[" "] * COLS for _ in range(ROWS)] for name in LAYERS}
    empty = background(image)
    for y in range(ROWS):
        for x in range(COLS):
            if (y, x) in empty:
                continue
            # Dissolve the outstretched arms and the lower edge instead of cutting them.
            fade = min(1, min(x, COLS - 1 - x) / 14, (ROWS - y) / 8)
            if fade < 1 and (x * 7 + y * 13) % 10 / 10 >= fade:
                continue
            red, green, blue = image[y][x]
            light = 0.3 * red + 0.59 * green + 0.11 * blue
            if green - red > 0.1 and green > blue:
                target = "phones" if 16 <= y <= 27 and not 26 <= x <= 62 else "neon"
                layers[target][y][x] = "$" if green > 0.45 else "+"
            elif light > 0.55:
                layers["light"][y][x] = RAMP[min(8, int(3 + (light - 0.55) * 13))]
            else:
                # Hair and clothes use a narrow dark range: stretch it.
                layers["base"][y][x] = RAMP[max(0, min(8, int((light - 0.1) * 26)))]
    return layers


def draw(layers, patches) -> None:
    for y, x, text, target in patches:
        for i, char in enumerate(text):
            if char == " ":
                continue
            for name in LAYERS:
                layers[name][y][x + i] = " "
            if char != "_":
                layers[target][y][x + i] = char


def rows(layers) -> dict[str, list[str]]:
    return {name: ["".join(row) for row in grid] for name, grid in layers.items()}


def main() -> None:
    source, output = sys.argv[1:]
    body = convert(pixels(source))
    draw(body, FACE)
    parts = {}
    for name, (region, patches) in PARTS.items():
        part = {layer: [[" "] * COLS for _ in range(ROWS)] for layer in LAYERS}
        draw(part, patches)
        parts[name] = rows(part)
        for y, x in REGIONS[region]:
            for layer in LAYERS:
                body[layer][y][x] = " "
    art = {"body": rows(body), **parts}
    text = [
        "// Generated by tools/ascii_avatar.py. Do not edit.", ".pragma library", "",
        f"var columns = {COLS}", f"var lines = {ROWS}", "var art = {",
    ]
    for name, layers in art.items():
        text.append(f"    {name}: {{")
        for layer, lines in layers.items():
            if any(line.strip() for line in lines):
                text.append(f"        {layer}: [")
                text += [f"            {json.dumps(line)}," for line in lines]
                text.append("        ],")
        text.append("    },")
    Path(output).write_text("\n".join([*text, "}"]) + "\n")


if __name__ == "__main__":
    main()
