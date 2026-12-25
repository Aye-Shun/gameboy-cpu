"""The memory map, timer and serial port, seen from the CPU's side of the bus."""

import unittest

from gameboy import CPU, Memory
from gameboy.cpu import HALTED

from .helpers import run_program


class MapTest(unittest.TestCase):
    def setUp(self):
        self.memory = Memory()

    def test_what_each_address_does_with_a_write(self):
        """Every address below the I/O area, one at a time."""
        for address in range(0xFF00):
            memory = self.memory
            memory.write(address, 0x5A)
            if address < 0x8000 or address >= 0xFEA0:  # ROM, unusable
                self.assertEqual(memory.read(address), 0, hex(address))
            else:
                self.assertEqual(memory.read(address), 0x5A, hex(address))
                if 0xE000 <= address < 0xFE00:
                    self.assertEqual(memory.read(address - 0x2000), 0x5A)
                elif 0xC000 <= address < 0xDE00:
                    self.assertEqual(memory.read(address + 0x2000), 0x5A)
                memory.write(address, 0)

    def test_high_ram_and_ie(self):
        for address in range(0xFF80, 0x10000):
            self.memory.write(address, address & 0xFF)
        for address in range(0xFF80, 0x10000):
            self.assertEqual(self.memory.read(address), address & 0xFF)

    def test_bits_that_do_not_exist_read_as_one(self):
        """The rows for these registers in Mooneye's unused_hwio test."""
        for address, mask in ((0xFF00, 0xC0), (0xFF02, 0x7E), (0xFF41, 0x80), (0xFF07, 0xF8), (0xFF0F, 0xE0)):
            for value in (0x00, mask):
                self.memory.write(address, value)
                self.assertEqual(self.memory.read(address) & mask, mask)
        # Sound has real registers that this project leaves out.
        absent = range(0xFF10, 0xFF40)
        for address in [0xFF03, *range(0xFF08, 0xFF0F), *range(0xFF4C, 0xFF80), *absent]:
            for value in (0x00, 0xFF):
                self.memory.write(address, value)
                self.assertEqual(self.memory.read(address), 0xFF)

    def test_load(self):
        cpu = CPU()
        cpu.load_rom(b"\x01\x02", start=0xC000)
        self.assertEqual((cpu.PC, cpu.memory.read(0xC001)), (0xC000, 2))
        for data, start in ((bytes(0xE001), 0), (b"\0", 0xE000), (b"\0", -1)):
            with self.assertRaises(ValueError):
                cpu.load_rom(data, start)

    def test_state_after_the_boot_rom(self):
        cpu = CPU()
        cpu.load_rom(bytes(0x14D) + b"\x42")
        cpu.skip_boot_rom()
        got = (cpu.A, cpu.F, cpu.B, cpu.C, cpu.D, cpu.E, cpu.H, cpu.L, cpu.SP, cpu.PC)
        self.assertEqual(got, (0x01, 0xB0, 0x00, 0x13, 0x00, 0xD8, 0x01, 0x4D, 0xFFFE, 0x0100))
        registers = {0xFF00: 0xCF, 0xFF40: 0x91, 0xFF41: 0x85, 0xFF44: 0, 0xFF47: 0xFC, 0xFF02: 0x7E, 0xFF04: 0xAB, 0xFF05: 0, 0xFF06: 0, 0xFF07: 0xF8, 0xFF0F: 0xE1, 0xFFFF: 0}
        for address, value in registers.items():
            self.assertEqual(cpu.memory.read(address), value, hex(address))
        cpu = CPU()
        cpu.skip_boot_rom()  # a checksum of zero leaves H and C clear
        self.assertEqual(cpu.F, 0x80)


class TimerTest(unittest.TestCase):
    DIV, TIMA, TMA, TAC = range(0xFF04, 0xFF08)

    def setUp(self):
        self.memory = Memory()

    def ticks(self, count):
        for _ in range(count):
            self.memory.tick()

    def test_periods(self):
        for select, period in ((4, 256), (5, 4), (6, 16), (7, 64)):
            self.memory = Memory()
            self.memory.write(self.TAC, select)
            for expected in range(1, 256):
                self.ticks(period - 1)
                self.assertEqual(self.memory.read(self.TIMA), expected - 1)
                self.ticks(1)
                self.assertEqual(self.memory.read(self.TIMA), expected)

    def test_off(self):
        self.memory.write(self.TAC, 1)
        self.ticks(1000)
        self.assertEqual(self.memory.read(self.TIMA), 0)
        self.assertEqual(self.memory.read(self.DIV), 1000 // 64)

    def test_div_wraps(self):
        self.ticks(64 * 256 - 1)
        self.assertEqual(self.memory.read(self.DIV), 255)
        self.ticks(1)
        self.assertEqual(self.memory.read(self.DIV), 0)

    def test_overflow_reloads_one_cycle_late(self):
        self.memory.write(self.TIMA, 0xFF)
        self.memory.write(self.TMA, 0xAB)
        self.memory.write(self.TAC, 5)
        seen = []
        for _ in range(9):
            self.ticks(1)
            seen.append((self.memory.read(self.TIMA), self.memory.interrupt_flags))
        self.assertEqual(seen, [(0xFF, 0)] * 3 + [(0, 0)] + [(0xAB, 4)] * 3 + [(0xAC, 4)] * 2)

    def test_switching_tac_can_count(self):
        """Counter at 32: bit 5 is set, bits 1, 3 and 7 are not."""
        for new, expected in ((3, 1), (0, 1), (4, 1), (5, 1), (6, 1), (7, 0)):
            self.memory = Memory()
            self.ticks(32)
            self.memory.write(self.TAC, 7)
            self.memory.write(self.TAC, new)
            self.assertEqual(self.memory.read(self.TIMA), expected, new)


class SerialTest(unittest.TestCase):
    def test_message(self):
        """The way test ROMs print: byte to SB, $81 to SC, wait for bit 7 to clear."""
        cpu, reason = run_program("""
            LD HL, message
            next:
            LD A, [HL+]
            OR A, A
            JR Z, done
            LDH [$01], A
            LD A, $81
            LDH [$02], A
            wait:
            LDH A, [$02]
            BIT 7, A
            JR NZ, wait
            JR next
            done: HALT
            message: .db 80, 97, 115, 115, 101, 100, 10, 0
        """)
        self.assertEqual((cpu.memory.serial_output, reason), (b"Passed\n", HALTED))

    def test_transfer_takes_1024_cycles_and_requests_an_interrupt(self):
        memory = Memory()
        memory.write(0xFF01, 0x55)
        memory.write(0xFF02, 0x81)
        for _ in range(1023):
            memory.tick()
        self.assertEqual((memory.read(0xFF02), memory.read(0xFF0F)), (0xFF, 0xE0))
        memory.tick()
        self.assertEqual((memory.read(0xFF02), memory.read(0xFF0F)), (0x7F, 0xE8))
        self.assertEqual(memory.read(0xFF01), 0xFF)  # nothing is connected

    def test_waiting_for_the_other_side_never_ends(self):
        memory = Memory()
        memory.write(0xFF01, 0x55)
        memory.write(0xFF02, 0x80)
        for _ in range(5000):
            memory.tick()
        self.assertEqual((memory.read(0xFF02), memory.serial_output), (0xFE, b""))
