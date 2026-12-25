"""Draws the README's instruction map from the emulator's own table.

    python docs/draw_opcodes.py
"""

import sys
from html import escape
from pathlib import Path

DOCS = Path(__file__).parent
sys.path.insert(0, str(DOCS.parent))
from gameboy.opcodes import ILLEGAL, MAIN  # noqa: E402

LEFT, TOP, WIDE, HIGH = 30, 58, 50, 25
FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
GROUPS = ("Load and store", "Arithmetic and logic", "Jump and call", "Rotate", "Control")
THEMES = {
    "light": {"ink": "#1f2328", "quiet": "#59636e", "edge": "#d1d9e0", "fills": ("#cfe3fb", "#fdd9c4", "#c3efe5", "#ddd5f9", "#e1e6eb")},
    "dark": {"ink": "#f0f6fc", "quiet": "#9198a1", "edge": "#3d444d", "fills": ("#173f6d", "#6b3418", "#0c5145", "#41367a", "#30363d")},
}


def group(op):
    word = op.text.split()[0]
    if word in ("LD", "LDH", "PUSH", "POP"):
        return 0
    if word in ("JR", "JP", "CALL", "RET", "RETI", "RST"):
        return 2
    if word.startswith("R"):
        return 3
    if word in ("NOP", "STOP", "HALT", "DI", "EI", "PREFIX"):
        return 4
    return 1


def draw(theme):
    width, height = LEFT + 16 * WIDE + 6, TOP + 16 * HIGH + 4
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="t">',
           '<title id="t">The Game Boy processor\'s 256 one-byte codes, colored by what they do</title>',
           f'<g font-family="{FONT}" font-size="12">']
    x = LEFT
    for name, fill in zip(GROUPS, theme["fills"]):
        out.append(f'<rect x="{x}" y="6" width="14" height="14" rx="3" fill="{fill}"/><text x="{x + 20}" y="17.5" fill="{theme["ink"]}">{name}</text>')
        x += 46 + 7.3 * len(name)
    out.append(f'<rect x="{x + .5}" y="6.5" width="13" height="13" rx="3" fill="none" stroke="{theme["edge"]}"/><text x="{x + 20}" y="17.5" fill="{theme["ink"]}">Unused</text>')
    for i in range(16):
        out.append(f'<text x="{LEFT + (i + .5) * WIDE}" y="{TOP - 9}" text-anchor="middle" fill="{theme["quiet"]}">x{i:X}</text>')
        out.append(f'<text x="2" y="{TOP + (i + .5) * HIGH + 4}" fill="{theme["quiet"]}">{i:X}x</text>')
    for code, op in enumerate(MAIN):
        x, y = LEFT + code % 16 * WIDE, TOP + code // 16 * HIGH
        if op is ILLEGAL:
            out.append(f'<rect x="{x + 1.5}" y="{y + 1.5}" width="{WIDE - 3}" height="{HIGH - 3}" rx="3" fill="none" stroke="{theme["edge"]}"/>')
            continue
        word = "$CB" if op.text == "PREFIX" else op.text.split()[0]
        out.append(f'<rect x="{x + 1}" y="{y + 1}" width="{WIDE - 2}" height="{HIGH - 2}" rx="3" fill="{theme["fills"][group(op)]}"/>'
                   f'<text x="{x + WIDE / 2}" y="{y + HIGH / 2 + 4}" text-anchor="middle" fill="{theme["ink"]}">{escape(word)}</text>')
    return "\n".join([*out, "</g>", "</svg>"]) + "\n"


for name, theme in THEMES.items():
    (DOCS / f"opcodes-{name}.svg").write_text(draw(theme))
