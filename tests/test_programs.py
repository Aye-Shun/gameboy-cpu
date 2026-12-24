"""Whole programs whose answers Python can work out for itself."""

import unittest
import zlib

from gameboy import CPU
from gameboy.cpu import HALTED

from .helpers import assemble, run_program

# CRC-32 one bit at a time. The register is held in C B E D, high byte to low.
CRC32 = """
    LD SP, $D000
    LD BC, $FFFF
    LD DE, $FFFF
    LD HL, $1000
    next_byte:
    LD A, H
    CP A, {end_high}
    JR NZ, more
    LD A, L
    CP A, {end_low}
    JR Z, done
    more:
    LD A, [HL+]
    XOR A, D
    LD D, A
    PUSH HL
    LD L, 8
    next_bit:
    SRL C
    RR B
    RR E
    RR D
    JR NC, no_xor
    LD A, C
    XOR A, $ED
    LD C, A
    LD A, B
    XOR A, $B8
    LD B, A
    LD A, E
    XOR A, $83
    LD E, A
    LD A, D
    XOR A, $20
    LD D, A
    no_xor:
    DEC L
    JR NZ, next_bit
    POP HL
    JR next_byte
    done:
    LD HL, $C000
    LD A, D
    CPL
    LD [HL+], A
    LD A, E
    CPL
    LD [HL+], A
    LD A, B
    CPL
    LD [HL+], A
    LD A, C
    CPL
    LD [HL], A
    HALT
"""

# F(n) for n in B, the slow way, to give CALL, RET and the stack some work.
FIBONACCI = """
    LD SP, $D000
    LD B, 13
    CALL fib
    HALT
    fib:                  # HL = F(B)
    LD A, B
    CP A, 2
    JR NC, recurse
    LD H, 0
    LD L, B
    RET
    recurse:
    PUSH BC
    DEC B
    CALL fib
    POP BC
    PUSH HL
    DEC B
    DEC B
    CALL fib
    POP DE
    ADD HL, DE
    RET
"""

# Powers of two as eight packed decimal digits, low byte first, at $C000.
DECIMAL_DOUBLING = """
    LD HL, $C000
    LD A, 1
    LD [HL], A
    LD B, 26
    double:
    LD HL, $C000
    LD C, 4
    OR A, A               # clear carry
    digits:
    LD A, [HL]
    ADC A, A
    DAA
    LD [HL+], A
    DEC C
    JR NZ, digits
    DEC B
    JR NZ, double
    HALT
"""

# Count 100 timer interrupts, sleeping in between.
TIMER_COUNT = """
    LD SP, $D000
    JP start
    .org $50
    INC B
    RETI
    start:
    LD A, $F0             # 16 steps of 4 cycles from here to the overflow
    LDH [$06], A
    LDH [$05], A
    LD A, 4
    LDH [$FF], A
    INC A
    LDH [$07], A
    EI
    sleep:
    HALT
    NOP
    LD A, B
    CP A, 100
    JR NZ, sleep
    XOR A, A
    LDH [$07], A
    LDH [$FF], A
    HALT
"""


class ProgramTest(unittest.TestCase):
    def test_readme_example(self):
        cpu = CPU()
        cpu.load_rom(bytes([0x06, 0x2A, 0x04, 0x76]))
        self.assertEqual(cpu.run(), HALTED)
        self.assertEqual((cpu.B, cpu.PC, cpu.cycles), (43, 4, 4))

    def test_crc32(self):
        for data in (b"", b"123456789", bytes(range(256)) * 2):
            end = 0x1000 + len(data)
            code = assemble(CRC32.format(end_high=end >> 8, end_low=end & 0xFF))
            cpu = CPU()
            cpu.load_rom(data, 0x1000)
            cpu.load_rom(code)
            self.assertEqual(cpu.run(), HALTED)
            self.assertEqual(int.from_bytes(cpu.memory.data[0xC000:0xC004], "little"), zlib.crc32(data))

    def test_recursive_fibonacci(self):
        cpu, reason = run_program(FIBONACCI)
        self.assertEqual((reason, cpu.H << 8 | cpu.L, cpu.SP), (HALTED, 233, 0xD000))

    def test_decimal_doubling(self):
        cpu, reason = run_program(DECIMAL_DOUBLING)
        digits = cpu.memory.data[0xC000:0xC004][::-1].hex()
        self.assertEqual((reason, int(digits)), (HALTED, 2**26))

    def test_timer_interrupts(self):
        cpu, reason = run_program(TIMER_COUNT)
        self.assertEqual((reason, cpu.B), (HALTED, 100))
        # 100 overflows, 64 cycles apart, plus the start and the end of the program.
        self.assertIn(cpu.cycles, range(6400, 6480))
