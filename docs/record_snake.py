"""Records docs/snake-light.gif and snake-dark.gif. Needs Pillow and a Mac's Menlo font.

    python3 -m docs.record_snake

Everything in the picture comes from the emulator: the screen, the buttons being
held, and the instructions the CPU ran to find out what the snake is about to hit.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from examples.autoplay import Player
from gameboy.__main__ import registers
from gameboy.disasm import decode
from gameboy.screen import FRAME_CYCLES, HEIGHT, WIDTH

MOVES, FRAMES_PER_MOVE = 170, 8
SKIPPED, SHOWN = 11, 11  # a move starts by looking up where the head is
LCD = ((0xD3, 0xDC, 0xB4), (0x9A, 0xA8, 0x79), (0x52, 0x61, 0x47), (0x1E, 0x2A, 0x23))
THEMES = {
    "light": dict(bg="#ffffff", body="#e8e8e4", edge="#c9ccc6", bezel="#5b6070", pad="#2d323b", held="#cf222e",
                  ink="#1f2328", muted="#59636e", accent="#0969da", line="#d1d9e0"),
    "dark": dict(bg="#0d1117", body="#c6c8c3", edge="#8b9089", bezel="#3f4452", pad="#23272f", held="#e5534b",
                 ink="#f0f6fc", muted="#9198a1", accent="#4493f8", line="#3d444d"),
}
W, H, S = 836, 470, 2  # drawn at twice the size, then shrunk to smooth the edges


def font(size):
    return ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", size * S)


def next_move(player):
    """Run until the snake has moved. Returns instructions, and the registers after them."""
    player.hold(player.choose())
    cpu, trace, move = player.cpu, [], None
    end = cpu.cycles + FRAMES_PER_MOVE * FRAME_CYCLES
    while cpu.cycles < end:
        if cpu.state == "running":
            length, text = decode(cpu.memory.read, cpu.PC)
            code = " ".join(f"{cpu.memory.read(cpu.PC + i):02X}" for i in range(length))
            trace.append((f"{cpu.PC:04X}", code, text, registers(cpu)))
            # The program sets its countdown back to 8, then calls the move.
            if move is None and len(trace) > 3 and trace[-4][2] == "LD A, $08" and trace[-2][2].startswith("CALL"):
                move = len(trace) - 1
        cpu.step()
    start = move + SKIPPED
    return trace[start:start + SHOWN], [part.split("=") for part in trace[start + SHOWN][3].split()][:6]


def draw(theme, pixels, held, trace, state):
    t = THEMES[theme]
    image = Image.new("RGB", (W * S, H * S), t["bg"])
    pen = ImageDraw.Draw(image)

    def box(x, y, w, h, fill, r=0, outline=None):
        pen.rounded_rectangle([x * S, y * S, (x + w) * S - 1, (y + h) * S - 1], r * S, fill, outline, S)

    box(2, 2, 384, 466, t["body"], 22, t["edge"])
    box(18, 18, 352, 316, t["bezel"], 12)
    screen = Image.frombytes("P", (WIDTH, HEIGHT), bytes(pixels))
    screen.putpalette([channel for shade in LCD for channel in shade])
    image.paste(screen.convert("RGB").resize((320 * S, 288 * S), Image.NEAREST), (34 * S, 32 * S))

    box(44, 382, 90, 30, t["pad"], 5)
    box(74, 352, 30, 90, t["pad"], 5)
    middle = {"left": (59, 397), "right": (119, 397), "up": (89, 367), "down": (89, 427)}
    if held:
        x, y = middle[held]
        box(x - 11, y - 11, 22, 22, t["held"], 5)
    for x, y in ((262, 396), (318, 374)):
        pen.ellipse([(x - 21) * S, (y - 21) * S, (x + 21) * S, (y + 21) * S], t["pad"])
    for x in (168, 210):
        box(x, 438, 32, 9, t["bezel"], 4)

    left = 418
    pen.text((left * S, 20 * S), "The CPU, checking the next tile", t["muted"], font(14))
    pen.line([left * S, 50 * S, (W - 2) * S, 50 * S], t["line"], S)
    for i, (address, code, text, _) in enumerate(trace):
        y = 64 + i * 27
        pen.text((left * S, y * S), address, t["muted"], font(15))
        pen.text(((left + 58) * S, y * S), code, t["accent"], font(15))
        pen.text(((left + 160) * S, y * S), text, t["ink"], font(15))
    pen.line([left * S, 372 * S, (W - 2) * S, 372 * S], t["line"], S)
    for i, (name, value) in enumerate(state):
        x, y = left + i % 3 * 140, 388 + i // 3 * 36
        pen.text((x * S, y * S), name, t["muted"], font(15))
        pen.text(((x + 32) * S, y * S), value, t["ink"], font(15))
    return image.resize((W, H), Image.LANCZOS)


def main():
    player = Player()
    for _ in range(3):
        player.cpu.run_frame()
    shots = []
    for _ in range(MOVES):
        trace, state = next_move(player)
        shots.append((bytes(player.cpu.memory.screen.pixels), player.held, trace, state))
    for theme in THEMES:
        images = [draw(theme, *shot) for shot in shots]
        palette = next(image for image, shot in zip(images, shots) if shot[1] == "up").quantize(128)
        images = [image.quantize(palette=palette, dither=Image.Dither.NONE) for image in images]
        path = Path(__file__).parent / f"snake-{theme}.gif"
        images[0].save(path, save_all=True, append_images=images[1:], duration=130, loop=0, optimize=True)
        print(path.name, f"{path.stat().st_size // 1024} KB, {player.length()} long at the end")


if __name__ == "__main__":
    main()
