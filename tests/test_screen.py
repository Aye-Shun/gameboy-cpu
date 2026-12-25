"""The screen and buttons. Rules from https://gbdev.io/pandocs/Graphics.html

Whole pictures are checked in test_external.py, against dmg-acid2.
"""

import unittest

from examples.autoplay import Player
from examples.build import HERE, build
from gameboy import CPU, Memory
from gameboy.cpu import LIMIT, RUNNING, STOPPED
from gameboy.screen import FRAME_CYCLES, WIDTH, to_png

from .helpers import assemble, read_png

LCDC, STAT, SCY, SCX, LY, LYC, DMA, BGP, OBP0, OBP1, WY, WX = range(0xFF40, 0xFF4C)
IF, IE = 0xFF0F, 0xFFFF


def screen_memory(control=0x91, **tiles):
    """Memory with the screen just switched on. Tile 1 is solid color 3, tile 2 is
    color 1 in its left pixel only, and tile 3 is color 2 in its top row only."""
    memory = Memory()
    memory.data[0x8010:0x8020] = b"\xFF" * 16
    memory.data[0x8020:0x8030] = b"\x80\x00" * 8
    memory.data[0x8030:0x8032] = b"\x00\xFF"
    memory.write(BGP, 0xE4)
    memory.write(OBP0, 0xE4)
    memory.write(OBP1, 0x1B)
    memory.write(LCDC, control)
    return memory


def ticks(memory, count):
    for _ in range(count):
        memory.tick()


def draw(memory):
    """One frame. Returns its lines."""
    ticks(memory, FRAME_CYCLES)
    pixels = bytes(memory.screen.pixels)
    return [pixels[i:i + WIDTH] for i in range(0, len(pixels), WIDTH)]


def sprite(memory, index, x, y, tile, flags=0):
    memory.data[0xFE00 + index * 4:0xFE04 + index * 4] = bytes((y + 16, x + 8, tile, flags))


class TimingTest(unittest.TestCase):
    def test_modes_and_lines_over_a_frame(self):
        memory = screen_memory()
        for frame in range(2):
            for line in range(154):
                for cycle in range(114):
                    if line >= 144:
                        mode = 1
                    else:
                        mode = 2 if cycle < 20 else 3 if cycle < 63 else 0
                    shown = 0 if line == 153 and cycle else line
                    self.assertEqual((memory.read(LY), memory.read(STAT) & 3), (shown, mode), (line, cycle))
                    memory.tick()
            self.assertEqual(memory.screen.frames, frame + 1)

    def test_vertical_blank_interrupt_comes_once_a_frame(self):
        memory = screen_memory()
        ticks(memory, 144 * 114 - 1)
        self.assertEqual(memory.interrupt_flags, 0)
        ticks(memory, 1)
        self.assertEqual(memory.interrupt_flags, 1)
        memory.write(IF, 0)
        ticks(memory, FRAME_CYCLES - 1)
        self.assertEqual(memory.interrupt_flags, 0)
        ticks(memory, 1)
        self.assertEqual(memory.interrupt_flags, 1)

    def count_stat(self, select, line=0):
        memory = screen_memory()
        memory.write(LYC, line)
        memory.write(STAT, select)
        memory.write(IF, 0)
        count = 0
        for _ in range(FRAME_CYCLES):
            memory.tick()
            count += memory.interrupt_flags >> 1 & 1
            memory.write(IF, 0)
        return count

    def test_stat_interrupts(self):
        self.assertEqual(self.count_stat(0x00), 0)
        self.assertEqual(self.count_stat(0x40, line=70), 1)
        self.assertEqual(self.count_stat(0x40, line=200), 0)
        self.assertEqual(self.count_stat(0x08), 144)
        self.assertEqual(self.count_stat(0x20), 144)
        self.assertEqual(self.count_stat(0x10), 1)

    def test_stat_reasons_that_touch_count_once(self):
        """Each horizontal blank runs straight into the next line's search."""
        self.assertEqual(self.count_stat(0x28), 145)

    def test_switched_off(self):
        memory = screen_memory()
        memory.data[0x9800:0x9C00] = b"\1" * 1024
        self.assertEqual(draw(memory)[0], b"\3" * WIDTH)
        ticks(memory, 1000)
        memory.write(LCDC, 0x11)
        memory.write(IF, 0)
        ticks(memory, FRAME_CYCLES)
        self.assertEqual((memory.read(LY), memory.read(STAT) & 3, memory.interrupt_flags), (0, 0, 0))
        self.assertEqual(set(memory.screen.pixels), {0})

    def test_program_can_wait_for_the_screen(self):
        cpu = CPU()
        cpu.load_rom(assemble("""
            .org $40
            INC B
            RETI
            .org $100
            LD A, 1
            LDH [$FF], A
            EI
            sleep: HALT
            JR sleep
        """))
        cpu.skip_boot_rom()
        cpu.memory.write(IF, 0)
        self.assertEqual(cpu.run(10 * FRAME_CYCLES), LIMIT)
        self.assertEqual(cpu.B, 10)


class DrawingTest(unittest.TestCase):
    def test_scrolling_wraps_around(self):
        memory = screen_memory()
        memory.data[0x9800] = 1
        memory.write(SCX, 0xFD)  # 3 pixels before the edge
        memory.write(SCY, 0xFE)
        lines = draw(memory)
        self.assertEqual([i for i in range(144) if lines[i][3] == 3], list(range(2, 10)))
        self.assertEqual([x for x in range(WIDTH) if lines[2][x]], list(range(3, 11)))

    def test_both_tile_areas(self):
        memory = screen_memory(0x81)
        memory.data[0x9000 + 0x10:0x9000 + 0x20] = b"\xFF\x00" * 8  # tile 1 here is color 1
        memory.data[0x8800:0x8810] = b"\x00\xFF" * 8  # tile 128 is color 2
        memory.data[0x9800:0x9802] = b"\x01\x80"
        self.assertEqual(draw(memory)[0][:24], b"\1" * 8 + b"\2" * 8 + b"\0" * 8)

    def test_second_map(self):
        memory = screen_memory(0x99)
        memory.data[0x9C00] = 1
        self.assertEqual(draw(memory)[0][:9], b"\3" * 8 + b"\0")

    def test_window_keeps_its_own_line_count(self):
        """Hide it for lines 20 to 29, and it carries on from where it stopped."""
        memory = screen_memory(0xF1)
        memory.data[0x9C00:0x9C20] = b"\3" * 32  # a mark in row 0
        memory.data[0x9C20:0x9C40] = b"\3" * 32  # and in row 8
        memory.write(WY, 16)
        memory.write(WX, 87)
        ticks(memory, 20 * 114)
        memory.write(LCDC, 0xD1)
        ticks(memory, 10 * 114)
        memory.write(LCDC, 0xF1)
        ticks(memory, FRAME_CYCLES - 30 * 114)
        lines = [memory.screen.pixels[i * WIDTH:(i + 1) * WIDTH] for i in range(144)]
        self.assertEqual([i for i in range(144) if lines[i][159]], [16, 34])
        self.assertEqual(lines[16], b"\0" * 80 + b"\2" * 80)

    def test_background_off_is_white_whatever_the_palette(self):
        memory = screen_memory(0x90)
        memory.write(BGP, 0xFF)
        self.assertEqual(set(draw(memory)[0]), {0})

    def test_sprite_flips_and_palettes(self):
        memory = screen_memory(0x93)
        for i, flags in enumerate((0x00, 0x20, 0x40, 0x10)):
            sprite(memory, i, 20 * i, 0, 3 if flags == 0x40 else 2, flags)
        lines = draw(memory)
        self.assertEqual((lines[0][0], lines[0][7]), (1, 0))
        self.assertEqual((lines[0][20], lines[0][27]), (0, 1))
        self.assertEqual((lines[0][40], lines[7][40]), (0, 2))
        self.assertEqual(lines[0][60], 2)

    def test_tall_sprite_ignores_the_low_bit_of_its_tile(self):
        memory = screen_memory(0x97)
        sprite(memory, 0, 0, 0, 3)  # tile 2 above tile 3
        lines = draw(memory)
        self.assertEqual([lines[y][1] for y in (0, 7, 8, 9)], [0, 0, 2, 0])

    def test_ten_sprites_a_line(self):
        """Those off to the side count too."""
        memory = screen_memory(0x93)
        sprite(memory, 0, -8, 0, 1)
        for i in range(1, 12):
            sprite(memory, i, 12 * i, 0, 1)
        line = draw(memory)[0]
        self.assertEqual([i for i in range(12) if line[12 * i]], list(range(1, 10)))

    def test_which_sprite_is_in_front(self):
        memory = screen_memory(0x93)
        sprite(memory, 0, 12, 0, 1)
        sprite(memory, 1, 10, 0, 1, 0x10)  # further left, so in front
        sprite(memory, 2, 40, 0, 1)
        sprite(memory, 3, 40, 0, 1, 0x10)  # same place, so behind
        line = draw(memory)[0]
        self.assertEqual(line[10:20], b"\0" * 8 + b"\3" * 2)
        self.assertEqual(line[40:48], b"\3" * 8)

    def test_a_sprite_behind_the_background_still_hides_others(self):
        memory = screen_memory(0x93)
        memory.data[0x9800] = 2  # color 1 at x=0, color 0 beside it
        sprite(memory, 0, 0, 0, 1, 0x80)
        sprite(memory, 1, 0, 0, 1)
        self.assertEqual(draw(memory)[0][:2], b"\1\3")

    def test_sprite_copy(self):
        memory = Memory()
        for i in range(0xA0):
            memory.write(0xC100 + i, i)
        memory.write(DMA, 0xC1)
        self.assertEqual(bytes(memory.data[0xFE00:0xFEA0]), bytes(range(0xA0)))
        self.assertEqual((memory.read(DMA), memory.data[0xFEA0]), (0xC1, 0))

    def test_png(self):
        pixels = bytes(i * 7 % 4 for i in range(160 * 144))
        self.assertEqual(read_png(to_png(pixels)), (160, 144, pixels))


class ButtonTest(unittest.TestCase):
    def test_each_button(self):
        for select, names in ((0x20, ("right", "left", "up", "down")), (0x10, ("a", "b", "select", "start"))):
            for bit, name in enumerate(names):
                memory = Memory()
                memory.write(0xFF00, select)
                memory.press(name)
                self.assertEqual(memory.read(0xFF00), 0xC0 | select | 0x0F & ~(1 << bit), name)
                self.assertEqual(memory.interrupt_flags, 0x10)
                memory.write(0xFF00, select ^ 0x30)  # the other group
                self.assertEqual(memory.read(0xFF00) & 0x0F, 0x0F)
                memory.write(0xFF00, select)
                memory.joypad.release(name)
                self.assertEqual(memory.read(0xFF00) & 0x0F, 0x0F)

    def test_unseen_and_unknown(self):
        memory = Memory()
        memory.write(0xFF00, 0x30)
        memory.press("a")
        self.assertEqual(memory.interrupt_flags, 0)
        with self.assertRaises(ValueError):
            memory.press("turbo")

    def test_a_button_ends_stop(self):
        cpu = CPU()
        cpu.load_rom(assemble("LD A, $10\nLDH [$00], A\nSTOP 0\nINC B\nHALT"))
        self.assertEqual(cpu.run(), STOPPED)
        cpu.press("left")  # not in the group being watched
        self.assertEqual(cpu.state, STOPPED)
        cpu.press("a")
        self.assertEqual(cpu.state, RUNNING)
        cpu.run()
        self.assertEqual(cpu.B, 1)


class SnakeTest(unittest.TestCase):
    def test_built_file_matches_the_source(self):
        self.assertEqual((HERE / "snake.gb").read_bytes(), build())

    def test_eating_makes_it_longer(self):
        player = Player()
        for _ in range(500):
            player.frame()
        self.assertGreater(player.length(), 4)

    def test_hitting_a_wall_starts_again(self):
        player = Player()
        for _ in range(100):
            player.cpu.run_frame()
        self.assertEqual(player.length(), 3)
        lengths = []
        for _ in range(200):
            player.cpu.run_frame()
            lengths.append(player.board()[9 * 32 + 5])
        self.assertIn(4, lengths[60:])  # a head back on the starting tile


if __name__ == "__main__":
    unittest.main()
