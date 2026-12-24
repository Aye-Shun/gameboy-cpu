"""Published test data, used if it is there and skipped if not.

None of it is in this repository. To run these, put files in tests/external/,
which git ignores:

  tests/external/sm83/v1/*.json   from https://github.com/SingleStepTests/sm83 (MIT)
  tests/external/blargg/*.gb      from https://github.com/retrio/gb-test-roms
                                  (no licence stated). Use the ROMs that report over
                                  the serial port and fit in 32 KiB: cpu_instrs/
                                  individual, instr_timing and mem_timing/individual.

The *CheckerTest classes always run. They feed the two checkers small made-up
inputs, to show that they can tell a pass from a failure.
"""

import json
import unittest
from pathlib import Path

from gameboy import CPU
from gameboy.cpu import LIMIT

from .helpers import assemble, flat_cpu

EXTERNAL = Path(__file__).parent / "external"
VECTOR_FILES = sorted((EXTERNAL / "sm83").glob("**/*.json"))
ROM_FILES = sorted((EXTERNAL / "blargg").glob("**/*.gb"))

ROM_MAX_CYCLES = 60_000_000  # about a minute of Game Boy time


def run_vector(cpu, vector):
    """Run one SingleStepTests case. Returns ([differences in state], cycles used)."""
    memory = cpu.memory
    start, end = vector["initial"], vector["final"]
    cpu.__init__(memory)
    cpu.PC, cpu.SP = start["pc"], start["sp"]
    for name in "abcdefhl":
        setattr(cpu, name.upper(), start[name])
    for address, value in start["ram"]:
        memory.data[address] = value
    memory.log.clear()
    used = cpu.step()

    wrong = []
    for name in ("a", "b", "c", "d", "e", "f", "h", "l", "pc", "sp"):
        expected = end[name] & 0xF0 if name == "f" else end[name]
        got = getattr(cpu, name.upper())
        if got != expected:
            wrong.append(f"{name}={got:02X}, expected {expected:02X}")
    for address, value in end["ram"]:
        if memory.data[address] != value:
            wrong.append(f"[{address:04X}]={memory.data[address]:02X}, expected {value:02X}")
    for address, _ in start["ram"] + end["ram"]:
        memory.data[address] = 0
    return wrong, used


def run_rom(rom):
    """Run a Blargg ROM until it prints a verdict. Returns (passed, what it printed)."""
    cpu = CPU()
    cpu.load_rom(rom)
    cpu.skip_boot_rom()
    reason = LIMIT
    while reason == LIMIT and cpu.cycles < ROM_MAX_CYCLES:
        reason = cpu.run(100_000)
        if b"Passed" in cpu.memory.serial_output or b"Failed" in cpu.memory.serial_output:
            break
    text = cpu.memory.serial_output.decode("latin-1")
    return "Passed" in text and "Failed" not in text, f"{text.strip()!r} ({reason})"


class VectorCheckerTest(unittest.TestCase):
    def vector(self):
        """ADD A, [HL] with 0x3A + 0xC6."""
        start = dict(pc=0x4000, sp=0xD000, a=0x3A, b=1, c=2, d=3, e=4, f=0, h=0xC0, l=0x10)
        ram = [[0x4000, 0x86], [0xC010, 0xC6]]
        return {
            "name": "86 made up",
            "initial": {**start, "ram": ram},
            "final": {**start, "pc": 0x4001, "a": 0, "f": 0xB0, "ram": ram},
        }

    def test_right_answer(self):
        self.assertEqual(run_vector(flat_cpu(), self.vector()), ([], 2))

    def test_wrong_answers(self):
        for change in ({"a": 1}, {"f": 0x90}, {"pc": 0x4002}, {"ram": [[0xC010, 0]]}):
            vector = self.vector()
            vector["final"].update(change)
            wrong, _ = run_vector(flat_cpu(), vector)
            self.assertEqual(len(wrong), 1, change)


class RomCheckerTest(unittest.TestCase):
    def rom(self, message):
        code = assemble(f"""
            .org $100
            LD HL, message
            next:
            LD A, [HL+]
            OR A, A
            JR Z, stop
            LDH [$01], A
            LD A, $81
            LDH [$02], A
            JR next
            stop: JR stop
            message: .db {", ".join(str(byte) for byte in message)}, 0
        """)
        return code.ljust(0x8000, b"\0")

    def test_verdicts(self):
        self.assertTrue(run_rom(self.rom(b"01-made up\n\nPassed\n"))[0])
        self.assertFalse(run_rom(self.rom(b"01-made up\n\nFailed #2\n"))[0])
        self.assertFalse(run_rom(self.rom(b"no verdict"))[0])


@unittest.skipUnless(VECTOR_FILES, "tests/external/sm83 has no .json files")
class SingleStepTest(unittest.TestCase):
    def test_vectors(self):
        cpu = flat_cpu()
        for path in VECTOR_FILES:
            with self.subTest(path.name):
                for vector in json.loads(path.read_text()):
                    wrong, used = run_vector(cpu, vector)
                    # HALT and STOP have no fixed length.
                    if path.stem not in ("10", "76") and used != len(vector["cycles"]):
                        wrong.append(f"{used} cycles, expected {len(vector['cycles'])}")
                    self.assertEqual(wrong, [], vector["name"])


@unittest.skipUnless(ROM_FILES, "tests/external/blargg has no .gb files")
class BlarggTest(unittest.TestCase):
    def test_roms(self):
        for path in ROM_FILES:
            with self.subTest(path.name):
                passed, printed = run_rom(path.read_bytes())
                self.assertTrue(passed, printed)
