"""Every opcode against the published table: spelling, length, cycles and flags."""

import random
import unittest

from gameboy.cpu import LOCKED, RUNNING
from gameboy.disasm import decode, disassemble
from gameboy.opcodes import ILLEGAL
from gameboy.opcodes import MAIN as OUR_MAIN
from gameboy.opcodes import PREFIXED as OUR_PREFIXED

from .helpers import MAIN, PREFIXED, assemble, flat_cpu

EVERY_OPCODE = [(bytes([i]), op) for i, op in enumerate(MAIN) if op and op.text != "PREFIX"]
EVERY_OPCODE += [(bytes([0xCB, i]), op) for i, op in enumerate(PREFIXED)]

FLAG_BITS = {"Z": 0x80, "N": 0x40, "H": 0x20, "C": 0x10}


def condition_holds(text, flags):
    """Whether the condition in the instruction's text, if any, is met."""
    for name, bit, wanted in (("NZ", 0x80, 0), ("NC", 0x10, 0), ("Z", 0x80, 1), ("C", 0x10, 1)):
        if text.startswith(tuple(f"{word} {name}" for word in ("JR", "JP", "CALL", "RET"))):
            return bool(flags & bit) == bool(wanted)
    return True


class OpcodeTableTest(unittest.TestCase):
    def test_table_was_copied_whole(self):
        self.assertEqual(len(MAIN), 256)
        self.assertEqual(MAIN.count(None), 11)
        self.assertEqual(len(PREFIXED), 256)
        self.assertEqual(len(EVERY_OPCODE), 500)

    def test_mnemonics(self):
        for opcode, published in enumerate(MAIN):
            with self.subTest(opcode=f"{opcode:02X}"):
                if published is None:
                    self.assertIs(OUR_MAIN[opcode], ILLEGAL)
                else:
                    self.assertEqual(OUR_MAIN[opcode].text, published.text)
        self.assertEqual([op.text for op in OUR_PREFIXED], [op.text for op in PREFIXED])

    def test_length(self):
        for code, published in EVERY_OPCODE:
            with self.subTest(published.text):
                memory = code + bytes(2)
                length, _ = decode(lambda address: memory[address], 0)
                self.assertEqual(length, published.length)
                if not published.text.startswith(("JP", "JR", "CALL", "RET", "RST")):
                    cpu = flat_cpu(code, at=0x1234)
                    cpu.step()
                    self.assertEqual(cpu.PC, 0x1234 + published.length)

    def test_cycles(self):
        for code, published in EVERY_OPCODE:
            for flags in range(0, 0x100, 0x10):
                with self.subTest(published.text, F=flags):
                    cpu = flat_cpu(code, F=flags, SP=0xD000)
                    expected = published.taken if condition_holds(published.text, flags) else published.not_taken
                    self.assertEqual(cpu.step(), expected)
                    self.assertEqual(cpu.cycles, expected)

    def test_flags_that_never_change_or_are_fixed(self):
        rng = random.Random(1)
        for code, published in EVERY_OPCODE:
            for _ in range(200):
                cpu = flat_cpu(code + rng.randbytes(2), at=rng.randrange(0x1000))
                for name in "ABCDEFHL":
                    setattr(cpu, name, rng.randrange(256))
                cpu.SP = rng.randrange(0x2000, 0x10000)
                before = cpu.F
                cpu.step()
                self.assertEqual(cpu.F & 0x0F, 0)
                for bit, rule in zip(FLAG_BITS.values(), published.flags):
                    if rule in "-01":
                        expected = before & bit if rule == "-" else bit * int(rule)
                        self.assertEqual(cpu.F & bit, expected, (published.text, before, cpu.F))

    def test_illegal_opcodes_lock_up(self):
        for opcode, published in enumerate(MAIN):
            if published is None:
                cpu = flat_cpu(bytes([opcode]))
                cpu.step()
                self.assertEqual(cpu.state, LOCKED)
                self.assertEqual(cpu.step(), 0)
                self.assertEqual((cpu.PC, cpu.cycles), (1, 1))

    def test_real_opcodes_do_not(self):
        for code, published in EVERY_OPCODE:
            if published.text not in ("HALT", "STOP n8"):
                cpu = flat_cpu(code)
                cpu.step()
                self.assertEqual(cpu.state, RUNNING)


class DisassemblerTest(unittest.TestCase):
    def test_round_trip(self):
        """Disassembling and assembling again gives back the same bytes."""
        rng = random.Random(2)
        for code, published in EVERY_OPCODE:
            if published.text == "LD HL, SP+e8":
                continue  # shown as SP-2, which the test assembler cannot read
            code += rng.randbytes(published.length - len(code))
            ((_, seen, text),) = disassemble(code)
            self.assertEqual(seen, code)
            # An address in high RAM is shown in full; the assembler keeps its low byte.
            self.assertEqual(assemble(text), code, text)

    def test_operands(self):
        code = bytes.fromhex("3E 05 E0 44 C3 50 01 18 FE 20 02 E8 FE F8 FE F8 05 CB 7E C7 D3")
        self.assertEqual(
            [text for _, _, text in disassemble(code, start=0x100)],
            ["LD A, $05", "LDH [$FF44], A", "JP $0150", "JR $0107", "JR NZ, $010D", "ADD SP, -2",
             "LD HL, SP-2", "LD HL, SP+5", "BIT 7, [HL]", "RST $00", "DB $D3"],
        )

    def test_addresses_in_high_memory(self):
        code = bytes.fromhex("D3 C3 50 81 18 7F CB 7E 3E 81")
        self.assertEqual(
            [(address, text) for address, _, text in disassemble(code, start=0xC000)],
            [(0xC000, "DB $D3"), (0xC001, "JP $8150"), (0xC004, "JR $C085"),
             (0xC006, "BIT 7, [HL]"), (0xC008, "LD A, $81")],
        )

    def test_decode_reads_the_bytes_after_the_opcode(self):
        for text in ("JP $1234", "LD A, $12", "BIT 7, H"):
            for start in (0x4000, 0xC000, 0xFFFF):
                cpu = flat_cpu()
                for i, byte in enumerate(assemble(text)):
                    cpu.memory.data[(start + i) % 0x10000] = byte
                self.assertEqual(decode(cpu.memory.data.__getitem__, start), (len(assemble(text)), text))
        self.assertEqual(decode(b"\xD3".__getitem__, 0), (1, "DB $D3"))

    def test_cut_off_at_the_end(self):
        for code, expected in (
            (b"\x3e", ["DB $3E"]),
            (b"\xcb", ["DB $CB"]),
            (b"\xc3\x00", ["DB $C3", "NOP"]),
        ):
            self.assertEqual([text for _, _, text in disassemble(code)], expected)
