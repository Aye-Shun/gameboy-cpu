"""Loads, the stack, jumps, and what each instruction does on the bus."""

import unittest

from .helpers import REGISTERS, assemble, flat_cpu

NAMES = "ABCDEHL"


def snapshot(cpu):
    return {name: getattr(cpu, name) for name in ("A", "B", "C", "D", "E", "F", "H", "L", "SP", "PC")}


class LoadTest(unittest.TestCase):
    def setUp(self):
        self.start = dict(A=0x01, B=0x23, C=0x45, D=0x67, E=0x89, F=0xB0, H=0xCD, L=0xEF, SP=0xD123)

    def run_one(self, text, memory=(), **changes):
        """Run one instruction and check that only `changes` differ afterwards."""
        code = assemble(text)
        cpu = flat_cpu(code, at=0x0200, **self.start)
        for address, value in memory:
            cpu.memory.data[address] = value
        before = snapshot(cpu)
        cpu.step()
        with self.subTest(text):
            self.assertEqual(snapshot(cpu), {**before, "PC": 0x0200 + len(code), **changes})
        return cpu

    def written(self, cpu):
        return [entry[1:] for entry in cpu.memory.log if entry[0] == "write"]

    def test_between_registers(self):
        for target in REGISTERS:
            for source in REGISTERS:
                if target == source == "[HL]":
                    continue  # that opcode is HALT
                value = 0x5A if source == "[HL]" else self.start[source]
                if target == "[HL]":
                    cpu = self.run_one(f"LD [HL], {source}")
                    self.assertEqual(self.written(cpu), [(0xCDEF, value)])
                else:
                    self.run_one(f"LD {target}, {source}", memory=[(0xCDEF, 0x5A)], **{target: value})

    def test_immediate(self):
        for name in NAMES:
            self.run_one(f"LD {name}, $5A", **{name: 0x5A})
        self.assertEqual(self.written(self.run_one("LD [HL], $5A")), [(0xCDEF, 0x5A)])
        self.run_one("LD BC, $1234", B=0x12, C=0x34)
        self.run_one("LD DE, $1234", D=0x12, E=0x34)
        self.run_one("LD HL, $1234", H=0x12, L=0x34)
        self.run_one("LD SP, $1234", SP=0x1234)
        self.run_one("LD SP, HL", SP=0xCDEF)

    def test_a_from_memory(self):
        for text, address, changes in (
            ("LD A, [BC]", 0x2345, {}),
            ("LD A, [DE]", 0x6789, {}),
            ("LD A, [HL+]", 0xCDEF, {"L": 0xF0}),
            ("LD A, [HL-]", 0xCDEF, {"L": 0xEE}),
            ("LD A, [$1234]", 0x1234, {}),
            ("LDH A, [$80]", 0xFF80, {}),
            ("LDH A, [C]", 0xFF45, {}),
        ):
            self.run_one(text, memory=[(address, 0x5A)], A=0x5A, **changes)

    def test_a_to_memory(self):
        for text, address, changes in (
            ("LD [BC], A", 0x2345, {}),
            ("LD [DE], A", 0x6789, {}),
            ("LD [HL+], A", 0xCDEF, {"L": 0xF0}),
            ("LD [HL-], A", 0xCDEF, {"L": 0xEE}),
            ("LD [$1234], A", 0x1234, {}),
            ("LDH [$80], A", 0xFF80, {}),
            ("LDH [C], A", 0xFF45, {}),
        ):
            self.assertEqual(self.written(self.run_one(text, **changes)), [(address, 0x01)])

    def test_hl_steps_wrap(self):
        self.start.update(H=0xFF, L=0xFF)
        self.run_one("LD A, [HL+]", memory=[(0xFFFF, 7)], A=7, H=0, L=0)
        self.start.update(H=0x00, L=0x00)
        self.run_one("LD A, [HL-]", memory=[(0, 7)], A=7, H=0xFF, L=0xFF)

    def test_store_sp(self):
        self.assertEqual(self.written(self.run_one("LD [$1234], SP")), [(0x1234, 0x23), (0x1235, 0xD1)])
        self.start["SP"] = 0x7FFE
        self.assertEqual(self.written(self.run_one("LD [$C0FF], SP")), [(0xC0FF, 0xFE), (0xC100, 0x7F)])
        self.assertEqual(self.written(self.run_one("LD [$FFFF], SP")), [(0xFFFF, 0xFE), (0x0000, 0x7F)])

    def test_push_and_pop(self):
        for pair, high, low in (("BC", "B", "C"), ("DE", "D", "E"), ("HL", "H", "L"), ("AF", "A", "F")):
            cpu = self.run_one(f"PUSH {pair}", SP=0xD121)
            self.assertEqual(self.written(cpu), [(0xD122, self.start[high]), (0xD121, self.start[low])])
            self.run_one(f"POP {pair}", memory=[(0xD123, 0x70), (0xD124, 0x12)], SP=0xD125, **{high: 0x12, low: 0x70})

    def test_pop_af_drops_the_low_four_bits(self):
        for low in range(256):
            self.run_one("POP AF", memory=[(0xD123, low), (0xD124, 0x12)], SP=0xD125, A=0x12, F=low & 0xF0)

    def test_stack_wraps(self):
        self.start["SP"] = 0x0001
        self.assertEqual(self.written(self.run_one("PUSH BC", SP=0xFFFF)), [(0x0000, 0x23), (0xFFFF, 0x45)])


class JumpTest(unittest.TestCase):
    """Conditional forms are run with all sixteen values of F."""

    CONDITIONS = {
        "": lambda f: True,
        "NZ": lambda f: not f & 0x80,
        "Z": lambda f: f & 0x80,
        "NC": lambda f: not f & 0x10,
        "C": lambda f: f & 0x10,
    }

    def cases(self, name, operand=""):
        for condition, holds in self.CONDITIONS.items():
            text = f"{name} " + ", ".join(part for part in (condition, operand) if part)
            for f in range(0, 256, 16):
                cpu = flat_cpu(assemble(text.strip()), at=0x4000, F=f, SP=0xD000)
                cpu.memory.data[0xD000:0xD002] = b"\x34\x12"
                length = len(assemble(text.strip()))
                cpu.step()
                self.assertEqual(cpu.F, f)
                yield cpu, bool(holds(f)), 0x4000 + length

    def test_jp(self):
        for cpu, taken, after in self.cases("JP", "$1234"):
            self.assertEqual((cpu.PC, cpu.SP), (0x1234 if taken else after, 0xD000))

    def test_call(self):
        for cpu, taken, after in self.cases("CALL", "$1234"):
            self.assertEqual((cpu.PC, cpu.SP), (0x1234, 0xCFFE) if taken else (after, 0xD000))
            if taken:
                self.assertEqual(cpu.memory.data[0xCFFE:0xD000], after.to_bytes(2, "little"))

    def test_call_pushes_the_whole_address(self):
        cpu = flat_cpu(assemble("CALL $1234"), at=0xABFA, SP=0xD000)
        cpu.step()
        self.assertEqual(cpu.memory.data[0xCFFE:0xD000], b"\xFD\xAB")

    def test_ret(self):
        for cpu, taken, after in self.cases("RET"):
            self.assertEqual((cpu.PC, cpu.SP), (0x1234, 0xD002) if taken else (after, 0xD000))

    def test_jr_every_offset(self):
        for opcode, f, taken in (
            (0x18, 0, 1), (0x20, 0, 1), (0x20, 0x80, 0), (0x28, 0x80, 1), (0x28, 0, 0),
            (0x30, 0, 1), (0x30, 0x10, 0), (0x38, 0x10, 1), (0x38, 0, 0),
        ):
            for offset in range(-128, 128):
                for start in (0x4000, 0x0000, 0xFFFD):
                    cpu = flat_cpu(bytes([opcode, offset % 256]), at=start, F=f)
                    cpu.step()
                    self.assertEqual(cpu.PC, (start + 2 + offset * taken) % 65536)

    def test_rst(self):
        for target in range(0, 0x40, 8):
            cpu = flat_cpu(assemble(f"RST ${target:02X}"), at=0x4000, SP=0xD000)
            cpu.step()
            self.assertEqual((cpu.PC, cpu.SP), (target, 0xCFFE))
            self.assertEqual(cpu.memory.data[0xCFFE:0xD000], b"\x01\x40")

    def test_jp_hl(self):
        cpu = flat_cpu(assemble("JP HL"), H=0x12, L=0x34)
        cpu.step()
        self.assertEqual(cpu.PC, 0x1234)


class BusTest(unittest.TestCase):
    """Which cycle each access happens in. r is a read, w a write, - is neither."""

    def test_order(self):
        for text, pattern in (
            ("NOP", "r"),
            ("LD A, [HL]", "rr"),
            ("LD [HL], A", "rw"),
            ("LD [HL], $12", "rrw"),
            ("INC [HL]", "rrw"),
            ("RLC [HL]", "rrrw"),
            ("BIT 0, [HL]", "rrr"),
            ("SET 0, [HL]", "rrrw"),
            ("LD A, [$C000]", "rrrr"),
            ("LD [$C000], A", "rrrw"),
            ("LDH A, [$80]", "rrr"),
            ("LDH [$80], A", "rrw"),
            ("LDH [C], A", "rw"),
            ("LD [$C000], SP", "rrrww"),
            ("PUSH BC", "r-ww"),
            ("POP BC", "rrr"),
            ("CALL $1234", "rrr-ww"),
            ("RST $08", "r-ww"),
            ("RET", "rrr-"),
            ("RETI", "rrr-"),
            ("RET NZ", "r-rr-"),
            ("RET Z", "r-"),
            ("JP $1234", "rrr-"),
            ("JP Z, $1234", "rrr"),
            ("JR 0", "rr-"),
            ("JP HL", "r"),
            ("ADD HL, BC", "r-"),
            ("INC BC", "r-"),
            ("LD SP, HL", "r-"),
            ("ADD SP, 1", "rr--"),
        ):
            with self.subTest(text):
                cpu = flat_cpu(assemble(text), H=0xC0, C=0x80, SP=0xD000)
                cpu.step()
                self.assertEqual("".join({"read": "r", "write": "w", "idle": "-"}[e[0]] for e in cpu.memory.log), pattern)
