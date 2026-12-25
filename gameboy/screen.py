"""The screen: 160 by 144 pixels in four shades, drawn one line at a time.

A frame is 154 lines of 114 M-cycles. Lines 0 to 143 are drawn, and the last ten
are the vertical blank, when programs change what will be on the next frame.

Real hardware sends pixels out one by one during mode 3. Here a whole line is
drawn at the moment mode 3 starts, so a register changed halfway along a line
takes effect on the next one.
"""

import struct
import zlib

WIDTH, HEIGHT = 160, 144
LINE_CYCLES = 114
FRAME_CYCLES = 154 * LINE_CYCLES

VBLANK_INTERRUPT, STAT_INTERRUPT = 0x01, 0x02

# The two low bits of STAT, and how long each lasts on a line that is drawn.
HBLANK, VBLANK, SEARCH, DRAW = range(4)
SEARCH_CYCLES, DRAW_CYCLES, HBLANK_CYCLES = 20, 43, 51

# Registers, as offsets from $FF40.
LCDC, STAT, SCY, SCX, LY, LYC, DMA, BGP, OBP0, OBP1, WY, WX = range(12)

# Bits of LCDC.
BACKGROUND_ON, SPRITES_ON, TALL_SPRITES, BACKGROUND_MAP = 0x01, 0x02, 0x04, 0x08
LOW_TILES, WINDOW_ON, WINDOW_MAP, SCREEN_ON = 0x10, 0x20, 0x40, 0x80

# A tile row is two bytes, and pixel n takes one bit from each. SPREAD turns a
# byte into a number with one bit in each of eight bytes, so that a row of
# color numbers is SPREAD[low] | SPREAD[high] << 1.
SPREAD = tuple(int.from_bytes(bytes(b >> 7 - i & 1 for i in range(8)), "big") for b in range(256))


def _palette(value):
    """A table for bytes.translate that turns color numbers into shades."""
    return bytes(value >> 2 * i & 3 for i in range(4)).ljust(256, b"\0")


class Screen:
    def __init__(self, data):
        self.data = data  # all 64 KiB: tiles, maps and sprites live in there
        self.registers = bytearray(12)
        self.on = False
        self.mode = HBLANK
        self.line = 0
        self.wait = 0  # M-cycles until the mode or line changes
        self.frames = 0  # how many have been finished
        self.pixels = bytearray(WIDTH * HEIGHT)  # shades, 0 (white) to 3 (black)
        self._stat_signal = False
        self._window_reached = False
        self._window_line = 0  # the window keeps its own count of lines drawn

    def skip_boot_rom(self):
        """The boot ROM leaves the screen on, near the end of a vertical blank."""
        self.registers[LCDC] = 0x91
        self.registers[BGP] = 0xFC
        self.on = True
        self.mode, self.line, self.wait = VBLANK, 0, LINE_CYCLES - 1
        self._stat_changed()

    # Time

    def advance(self):
        """Move to the next mode. Call when `wait` gets to zero. Returns interrupts."""
        if self.mode == SEARCH:
            self._draw_line()
            self.mode, self.wait = DRAW, DRAW_CYCLES
        elif self.mode == DRAW:
            self.mode, self.wait = HBLANK, HBLANK_CYCLES
        elif self.mode == HBLANK:
            self.line += 1
            if self.line == HEIGHT:
                self.mode, self.wait = VBLANK, LINE_CYCLES
                self.frames += 1
                return VBLANK_INTERRUPT | self._stat_changed()
            self.mode, self.wait = SEARCH, SEARCH_CYCLES
        elif self.line == 0:
            self._start_frame()
        elif self.line == 153:
            # LY shows 153 for only one cycle, then 0 for the rest of the line.
            self.line, self.wait = 0, LINE_CYCLES - 1
        else:
            self.line += 1
            self.wait = 1 if self.line == 153 else LINE_CYCLES
        return self._stat_changed()

    def _start_frame(self):
        self.mode, self.line, self.wait = SEARCH, 0, SEARCH_CYCLES
        self._window_reached = False
        self._window_line = 0

    def _stat_changed(self):
        """STAT can ask for an interrupt for four reasons, which share one wire.

        Only the wire going from low to high counts, so a second reason that
        starts before the first has ended goes unnoticed.
        """
        select = self.registers[STAT]
        signal = self.on and bool(
            select & 0x40 and self.line == self.registers[LYC]
            or select & 0x20 and self.mode == SEARCH
            or select & 0x10 and self.mode == VBLANK
            or select & 0x08 and self.mode == HBLANK
        )
        rose = signal and not self._stat_signal
        self._stat_signal = signal
        return STAT_INTERRUPT if rose else 0

    # Registers

    def read(self, register):
        if register == STAT:
            same_line = 0x04 if self.line == self.registers[LYC] else 0
            return 0x80 | self.registers[STAT] | same_line | self.mode
        if register == LY:
            return self.line
        return self.registers[register]

    def write(self, register, value):
        """Returns interrupts, since changing STAT or LYC can cause one."""
        if register == LY:
            return 0
        if register == STAT:
            value &= 0x78
        self.registers[register] = value
        if register == LCDC and bool(value & SCREEN_ON) != self.on:
            self.on = not self.on
            self._start_frame()
            if not self.on:
                self.mode = HBLANK
                self.pixels = bytearray(WIDTH * HEIGHT)
        return self._stat_changed()

    # Drawing

    def _draw_line(self):
        registers, control, y = self.registers, self.registers[LCDC], self.line
        colors = bytearray(WIDTH)  # color numbers, before the palette
        if y == registers[WY]:
            self._window_reached = True
        if control & BACKGROUND_ON:
            left = registers[SCX]
            row = self._tile_row(control & BACKGROUND_MAP, (y + registers[SCY]) & 0xFF, left >> 3)
            colors[:] = row[left & 7:][:WIDTH]
            if control & WINDOW_ON and self._window_reached and registers[WX] < WIDTH + 7:
                row = self._tile_row(control & WINDOW_MAP, self._window_line, 0)
                self._window_line += 1
                start = registers[WX] - 7
                if start < 0:
                    row, start = row[-start:], 0
                colors[start:] = row[:WIDTH - start]
            shades = colors.translate(_palette(registers[BGP]))
        else:
            shades = bytearray(WIDTH)
        if control & SPRITES_ON:
            self._draw_sprites(shades, colors)
        self.pixels[y * WIDTH:(y + 1) * WIDTH] = shades

    def _tile_row(self, second_map, y, column):
        """Color numbers for 21 tiles, enough to fill a line that starts mid-tile."""
        data = self.data
        cells = (0x9C00 if second_map else 0x9800) + (y >> 3) * 32
        low_tiles = self.registers[LCDC] & LOW_TILES
        row = bytearray()
        for i in range(column, column + 21):
            tile = data[cells + (i & 31)]
            if low_tiles or tile > 127:
                address = 0x8000 + tile * 16
            else:
                address = 0x9000 + tile * 16
            address += (y & 7) * 2
            row += (SPREAD[data[address]] | SPREAD[data[address + 1]] << 1).to_bytes(8, "big")
        return row

    def _draw_sprites(self, shades, colors):
        data, y = self.data, self.line
        height = 16 if self.registers[LCDC] & TALL_SPRITES else 8
        found = [i for i in range(0xFE00, 0xFEA0, 4) if 0 <= y - data[i] + 16 < height][:10]
        # The leftmost sprite wins, and the earlier one if two share a column.
        # Its pixel is final even when the background then covers it.
        taken = set()
        for i in sorted(found, key=lambda i: data[i + 1]):
            top, left, tile, flags = data[i] - 16, data[i + 1] - 8, data[i + 2], data[i + 3]
            row = y - top
            if flags & 0x40:  # upside down
                row = height - 1 - row
            if height == 16:
                tile &= 0xFE
            address = 0x8000 + tile * 16 + row * 2
            pixels = (SPREAD[data[address]] | SPREAD[data[address + 1]] << 1).to_bytes(8, "big")
            if flags & 0x20:  # mirrored
                pixels = pixels[::-1]
            palette = self.registers[OBP1 if flags & 0x10 else OBP0]
            for x, color in enumerate(pixels, left):
                if color and 0 <= x < WIDTH and x not in taken:
                    taken.add(x)
                    if not (flags & 0x80 and colors[x]):
                        shades[x] = palette >> 2 * color & 3


def to_png(pixels, scale=1):
    """The picture as a PNG file: gray, two bits a pixel."""
    lines = bytearray()
    for start in range(0, len(pixels), WIDTH):
        line = bytes(3 - shade for shade in pixels[start:start + WIDTH] for _ in range(scale))
        packed = bytes(a << 6 | b << 4 | c << 2 | d for a, b, c, d in zip(*[iter(line)] * 4))
        lines += (b"\0" + packed) * scale

    def chunk(name, body):
        return struct.pack(">I", len(body)) + name + body + struct.pack(">I", zlib.crc32(name + body))

    header = struct.pack(">IIBBBBB", WIDTH * scale, HEIGHT * scale, 2, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(lines, 9)) + chunk(b"IEND", b"")
