"""Arithmetic and flags, over every possible input where that is practical.

Expected values are worked out differently from the way the CPU does it. Carries
into bit 4 come from comparing the operands with the full result, rotates from
moving characters in a string of bits, and DAA from ordinary decimal sums.
"""

import random
import unittest

from .helpers import REGISTERS, assemble, flat_cpu


def flags(z, n, h, c):
    return bool(z) << 7 | bool(n) << 6 | bool(h) << 5 | bool(c) << 4


def add(a, b, carry):
    total = a + b + carry
    return total & 0xFF, flags(total & 0xFF == 0, 0, (a ^ b ^ total) & 0x10, total & 0x100)


def subtract(a, b, carry):
    total = a - b - carry
    return total & 0xFF, flags(total & 0xFF == 0, 1, (a ^ b ^ total) & 0x10, total < 0)


ALU = {
    "ADD": lambda a, b, carry: add(a, b, 0),
    "ADC": add,
    "SUB": lambda a, b, carry: subtract(a, b, 0),
    "SBC": subtract,
    "CP": lambda a, b, carry: (a, subtract(a, b, 0)[1]),
    "AND": lambda a, b, carry: (a & b, flags(a & b == 0, 0, 1, 0)),
    "XOR": lambda a, b, carry: (a ^ b, flags(a == b, 0, 0, 0)),
    "OR": lambda a, b, carry: (a | b, flags(a + b == 0, 0, 0, 0)),
}


class AluTest(unittest.TestCase):
    def test_every_input(self):
        """8 operations x 256 values of A x 256 operands x carry in or not."""
        for name, expected in ALU.items():
            cpu = flat_cpu(assemble(f"{name} A, 0"))
            code = cpu.memory.data
            for a in range(256):
                for b in range(256):
                    code[1] = b
                    for carry in (0, 1):
                        # Set the other flags to the opposite of carry, so that
                        # nothing can lean on them.
                        cpu.PC, cpu.A, cpu.F = 0, a, 0x10 if carry else 0xE0
                        cpu.step()
                        if (cpu.A, cpu.F) != expected(a, b, carry):
                            self.fail(f"{name} {a:02X},{b:02X},{carry} gave {cpu.A:02X} {cpu.F:02X}")
                cpu.memory.log.clear()

    def test_every_source(self):
        rng = random.Random(3)
        for name, expected in ALU.items():
            for source in REGISTERS:
                for _ in range(50):
                    cpu = flat_cpu(assemble(f"{name} A, {source}"), at=0x100, F=rng.randrange(0, 256, 16))
                    values = rng.sample(range(1, 256), 8)
                    for register, value in zip("ABCDEHL", values):
                        setattr(cpu, register, value)
                    cpu.memory.data[cpu.H << 8 | cpu.L] = values[7]
                    b = values[7] if source == "[HL]" else getattr(cpu, source)
                    before = bytes(cpu.registers[:6])
                    want = expected(cpu.A, b, cpu.F >> 4 & 1)
                    cpu.step()
                    self.assertEqual((cpu.A, cpu.F), want, f"{name} {source}")
                    self.assertEqual(cpu.registers[:6], before)


class IncrementTest(unittest.TestCase):
    def test_every_value_in_every_place(self):
        for name, n, change in (("INC", 0, 1), ("DEC", 1, -1)):
            for place in REGISTERS:
                code = assemble(f"{name} {place}")
                cpu = flat_cpu(code)
                for value in range(256):
                    for old_flags in range(0, 256, 16):
                        cpu.PC, cpu.H, cpu.L, cpu.F = 0, 0xC0, 0x00, old_flags
                        if place == "[HL]":
                            cpu.memory.data[0xC000] = value
                        else:
                            setattr(cpu, place, value)
                        cpu.step()
                        got = cpu.memory.data[0xC000] if place == "[HL]" else getattr(cpu, place)
                        total = value + change
                        want = flags(total & 0xFF == 0, n, (value ^ total) & 0x10, old_flags & 0x10)
                        self.assertEqual((got, cpu.F), (total & 0xFF, want), (name, place, value))


class DecimalTest(unittest.TestCase):
    def run_pair(self, code, a, b, carry):
        cpu = self.cpu
        cpu.memory.data[:3] = code[:1] + bytes([b]) + code[2:]
        cpu.PC, cpu.A, cpu.F = 0, a, carry << 4
        cpu.step()
        cpu.step()
        return int(f"{cpu.A:02X}"), cpu.F  # int() refuses anything that is not decimal

    def test_decimal_sums(self):
        """ADC or SBC, then DAA, against ordinary arithmetic on 0 to 99."""
        self.cpu = flat_cpu()
        adc, sbc = assemble("ADC A, 0\nDAA"), assemble("SBC A, 0\nDAA")
        for x in range(100):
            for y in range(100):
                for carry in (0, 1):
                    bcd_x, bcd_y = int(str(x), 16), int(str(y), 16)
                    total = x + y + carry
                    self.assertEqual(
                        self.run_pair(adc, bcd_x, bcd_y, carry),
                        (total % 100, flags(total % 100 == 0, 0, 0, total > 99)),
                    )
                    total = x - y - carry
                    self.assertEqual(
                        self.run_pair(sbc, bcd_x, bcd_y, carry),
                        (total % 100, flags(total % 100 == 0, 1, 0, total < 0)),
                    )

    def test_every_input(self):
        """All 4096 states, including ones no decimal sum can produce.

        The rule is the one in the RGBDS manual, gbz80(7).
        """
        cpu = flat_cpu(assemble("DAA"))
        for a in range(256):
            for old in range(0, 256, 16):
                n, h, c = old & 0x40, old & 0x20, old & 0x10
                if n:
                    result = a - (6 if h else 0) - (0x60 if c else 0)
                else:
                    low = 6 if h or a % 16 >= 10 else 0
                    c = c or a >= 0x9A
                    result = a + low + (0x60 if c else 0)
                cpu.PC, cpu.A, cpu.F = 0, a, old
                cpu.step()
                self.assertEqual((cpu.A, cpu.F), (result % 256, flags(result % 256 == 0, n, 0, c)), (a, old))


class FlagInstructionTest(unittest.TestCase):
    def test_cpl_scf_ccf(self):
        for a in range(256):
            for old in range(0, 256, 16):
                z, carry = old & 0x80, old >> 4 & 1
                for name, want in (
                    ("CPL", (255 - a, old | 0x60)),
                    ("SCF", (a, z | 0x10)),
                    ("CCF", (a, z | (1 - carry) << 4)),
                ):
                    cpu = flat_cpu(assemble(name), A=a, F=old)
                    cpu.step()
                    self.assertEqual((cpu.A, cpu.F), want, name)


# Each takes the byte as eight characters and the old carry as one, and returns
# the new byte and the new carry.
ROTATES = {
    "RLC": lambda b, c: (b[1:] + b[0], b[0]),
    "RRC": lambda b, c: (b[7] + b[:7], b[7]),
    "RL": lambda b, c: (b[1:] + c, b[0]),
    "RR": lambda b, c: (c + b[:7], b[7]),
    "SLA": lambda b, c: (b[1:] + "0", b[0]),
    "SRA": lambda b, c: (b[0] + b[:7], b[7]),
    "SWAP": lambda b, c: (b[4:] + b[:4], "0"),
    "SRL": lambda b, c: ("0" + b[:7], b[7]),
}


class BitTest(unittest.TestCase):
    def check(self, text, place, model):
        """Run `text` for every byte and every F, with `place` holding the byte."""
        cpu = flat_cpu(assemble(text))
        for value in range(256):
            for old in range(0, 256, 16):
                cpu.PC, cpu.H, cpu.L, cpu.F = 0, 0xC0, 0x00, old
                if place == "[HL]":
                    cpu.memory.data[0xC000] = value
                else:
                    setattr(cpu, place, value)
                cpu.step()
                got = cpu.memory.data[0xC000] if place == "[HL]" else getattr(cpu, place)
                self.assertEqual((got, cpu.F), model(value, old), (text, value, old))
            cpu.memory.log.clear()

    def test_rotates_and_shifts(self):
        for name, rotate in ROTATES.items():
            def model(value, old):
                bits, carry = rotate(f"{value:08b}", str(old >> 4 & 1))
                return int(bits, 2), flags("1" not in bits, 0, 0, carry == "1")

            for place in REGISTERS:
                self.check(f"{name} {place}", place, model)

    def test_short_rotates_of_a_clear_z(self):
        for name in ("RLC", "RRC", "RL", "RR"):
            def model(value, old):
                bits, carry = ROTATES[name](f"{value:08b}", str(old >> 4 & 1))
                return int(bits, 2), flags(0, 0, 0, carry == "1")

            self.check(name + "A", "A", model)

    def test_single_bits(self):
        for bit in range(8):
            place_value = 2**bit

            def test(value, old):
                is_set = value // place_value % 2
                return value, flags(not is_set, 0, 1, old & 0x10)

            def reset(value, old):
                return value - value // place_value % 2 * place_value, old

            def set_(value, old):
                return value + (1 - value // place_value % 2) * place_value, old

            for place in REGISTERS:
                self.check(f"BIT {bit}, {place}", place, test)
                self.check(f"RES {bit}, {place}", place, reset)
                self.check(f"SET {bit}, {place}", place, set_)


class SixteenBitTest(unittest.TestCase):
    def test_sp_plus_offset(self):
        """Every low byte of SP with every offset, for four high bytes."""
        for high in (0x00, 0x12, 0x7F, 0xFF):
            for text in ("ADD SP, 0", "LD HL, SP+0"):
                cpu = flat_cpu(assemble(text))
                for low in range(256):
                    sp = high << 8 | low
                    for offset in range(-128, 128):
                        cpu.memory.data[1] = offset % 256
                        cpu.PC, cpu.SP, cpu.F = 0, sp, 0xF0
                        cpu.step()
                        # Carries out of bits 3 and 7 of the 16-bit sum.
                        carries = sp ^ (offset % 65536) ^ (sp + offset)
                        want = (sp + offset) % 65536, flags(0, 0, carries & 0x10, carries & 0x100)
                        if text.startswith("LD"):
                            self.assertEqual(cpu.SP, sp)
                            cpu.SP = cpu.H << 8 | cpu.L
                        self.assertEqual((cpu.SP, cpu.F), want, (text, sp, offset))
                    cpu.memory.log.clear()

    def test_add_hl(self):
        rng = random.Random(4)
        edges = [0x0000, 0x0001, 0x00FF, 0x0100, 0x0FFF, 0x1000, 0x7FFF, 0x8000, 0xEFFF, 0xF000, 0xFFFF]
        pairs = [(x, y) for x in edges for y in edges]
        pairs += [(rng.randrange(65536), rng.randrange(65536)) for _ in range(20_000)]
        for register in ("BC", "DE", "HL", "SP"):
            cpu = flat_cpu(assemble(f"ADD HL, {register}"))
            for hl, value in pairs:
                cpu.PC, cpu.H, cpu.L, cpu.F = 0, hl >> 8, hl & 0xFF, hl & 0xF0
                if register == "SP":
                    cpu.SP = value
                elif register == "HL":
                    value = hl
                else:
                    setattr(cpu, register[0], value >> 8)
                    setattr(cpu, register[1], value & 0xFF)
                old_z = cpu.F & 0x80
                cpu.step()
                total = hl + value
                want = total % 65536, flags(old_z, 0, (hl ^ value ^ total) & 0x1000, total > 65535)
                self.assertEqual((cpu.H << 8 | cpu.L, cpu.F), want, (register, hl, value))

    def test_inc_and_dec_every_value(self):
        for register in ("BC", "DE", "HL", "SP"):
            for name, change in (("INC", 1), ("DEC", -1)):
                cpu = flat_cpu(assemble(f"{name} {register}"), F=0xF0)
                for value in range(65536):
                    cpu.PC = 0
                    if register == "SP":
                        cpu.SP = value
                    else:
                        setattr(cpu, register[0], value >> 8)
                        setattr(cpu, register[1], value & 0xFF)
                    cpu.step()
                    got = cpu.SP if register == "SP" else (
                        getattr(cpu, register[0]) << 8 | getattr(cpu, register[1])
                    )
                    if got != (value + change) % 65536 or cpu.F != 0xF0:
                        self.fail(f"{name} {register} of {value:04X} gave {got:04X}, F={cpu.F:02X}")
                cpu.memory.log.clear()
