"""Published test data, used if it is there and skipped if not.

None of it is in this repository. GitHub Actions downloads it for every push, and
.github/workflows/tests.yml shows the steps. To run these yourself, put files in
tests/external/, which git ignores:

  tests/external/sm83/v1/*.json   from https://github.com/SingleStepTests/sm83 (MIT)
  tests/external/blargg/*.gb      from https://github.com/retrio/gb-test-roms
                                  (no licence stated). Use the ROMs that report over
                                  the serial port and fit in 32 KiB: cpu_instrs/
                                  individual, instr_timing and mem_timing/individual.
  tests/external/acid/            dmg-acid2.gb and img/reference-dmg.png from
                                  https://github.com/mattcurrie/dmg-acid2 (MIT)

The *CheckerTest classes always run. They feed the two checkers small made-up
inputs, to show that they can tell a pass from a failure.
"""

import json
import unittest
from pathlib import Path

from gameboy import CPU
from gameboy.cpu import LIMIT

from .helpers import assemble, flat_cpu, read_png

EXTERNAL = Path(__file__).parent / "external"
VECTOR_FILES = sorted((EXTERNAL / "sm83").glob("**/*.json"))
ROM_FILES = sorted((EXTERNAL / "blargg").glob("**/*.gb"))
ACID_ROM, ACID_PICTURE = EXTERNAL / "acid/dmg-acid2.gb", EXTERNAL / "acid/reference-dmg.png"

ROM_MAX_CYCLES = 60_000_000  # about a minute of Game Boy time


def bus_activity(cycles):
    """A case's cycles, written the way FlatMemory logs them."""
    activity = []
    for address, value, pins in cycles:
        if pins == "---":
            activity.append(("idle",))
        elif pins == "r-m":
            activity.append(("read", address))
        else:
            activity.append(("write", address, value))
    return activity


def run_vector(cpu, vector):
    """Run one SingleStepTests case. Returns a list of what came out differently.

    That covers the registers, memory, the interrupt switch, and what the CPU did
    on the bus in each cycle.
    """
    memory = cpu.memory
    start, end = vector["initial"], vector["final"]
    cpu.__init__(memory)
    cpu.PC, cpu.SP = start["pc"], start["sp"]
    for name in "abcdefhl":
        setattr(cpu, name.upper(), start[name])
    for address, value in start["ram"]:
        memory.data[address] = value
    cpu.ime = bool(start["ime"])
    memory.log.clear()
    cpu.step()

    wrong = []
    for name in ("a", "b", "c", "d", "e", "f", "h", "l", "pc", "sp"):
        expected = end[name] & 0xF0 if name == "f" else end[name]
        got = getattr(cpu, name.upper())
        if got != expected:
            wrong.append(f"{name}={got:02X}, expected {expected:02X}")
    for address, value in end["ram"]:
        if memory.data[address] != value:
            wrong.append(f"[{address:04X}]={memory.data[address]:02X}, expected {value:02X}")
    if cpu.ime != bool(end["ime"]):
        wrong.append(f"ime={cpu.ime}")
    if cpu._ei_pending != bool(end.get("ei", 0)):
        wrong.append(f"EI pending={cpu._ei_pending}")
    # HALT and STOP have no fixed length: the CPU sits idle until something ends them.
    if vector["name"][:2] not in ("10", "76") and memory.log != bus_activity(vector["cycles"]):
        wrong.append(f"bus {memory.log}, expected {bus_activity(vector['cycles'])}")
    for address, _ in start["ram"] + end["ram"]:
        memory.data[address] = 0
    return wrong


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
        start = dict(pc=0x4000, sp=0xD000, a=0x3A, b=1, c=2, d=3, e=4, f=0, h=0xC0, l=0x10, ime=0)
        ram = [[0x4000, 0x86], [0xC010, 0xC6]]
        return {
            "name": "86 made up",
            "initial": {**start, "ram": ram},
            "final": {**start, "pc": 0x4001, "a": 0, "f": 0xB0, "ram": ram},
            "cycles": [[0x4000, 0x86, "r-m"], [0xC010, 0xC6, "r-m"]],
        }

    def test_right_answer(self):
        self.assertEqual(run_vector(flat_cpu(), self.vector()), [])

    def test_wrong_answers(self):
        for change in ({"a": 1}, {"f": 0x90}, {"pc": 0x4002}, {"ram": [[0xC010, 0]]}, {"ime": 1}, {"ei": 1}):
            vector = self.vector()
            vector["final"].update(change)
            self.assertEqual(len(run_vector(flat_cpu(), vector)), 1, change)

    def test_wrong_bus_activity(self):
        opcode, operand = self.vector()["cycles"]
        idle = [0xC010, 0xC6, "---"]
        for cycles in ([opcode], [opcode, idle], [operand, opcode], [opcode, operand, idle]):
            vector = {**self.vector(), "cycles": cycles}
            self.assertEqual(len(run_vector(flat_cpu(), vector)), 1, cycles)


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
                    if path.stem == "10":
                        # These cases count STOP as one byte. Pan Docs says it is
                        # normally two, with the second ignored, and so does the CPU.
                        vector["final"]["pc"] = (vector["final"]["pc"] + 1) & 0xFFFF
                    self.assertEqual(run_vector(cpu, vector), [], vector["name"])


@unittest.skipUnless(ROM_FILES, "tests/external/blargg has no .gb files")
class BlarggTest(unittest.TestCase):
    def test_roms(self):
        for path in ROM_FILES:
            with self.subTest(path.name):
                passed, printed = run_rom(path.read_bytes())
                self.assertTrue(passed, printed)


@unittest.skipUnless(ACID_ROM.exists(), "tests/external/acid has no dmg-acid2.gb")
class AcidTest(unittest.TestCase):
    def test_every_pixel(self):
        cpu = CPU()
        cpu.load_rom(ACID_ROM.read_bytes())
        cpu.skip_boot_rom()
        for _ in range(10):
            cpu.run_frame()
        width, height, expected = read_png(ACID_PICTURE.read_bytes())
        self.assertEqual((width, height), (160, 144))
        self.assertEqual(bytes(cpu.memory.screen.pixels), expected)
