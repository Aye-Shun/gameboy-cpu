"""Shared by the tests: the published opcode table, an assembler and a flat memory.

The assembler is built from opcode_table.txt and does not import the emulator's own
tables, so a wrong opcode number in gameboy/opcodes.py cannot hide in both places.
"""

import re
from pathlib import Path
from typing import NamedTuple

from gameboy import CPU
from gameboy.timer import Timer

REGISTERS = ("B", "C", "D", "E", "H", "L", "[HL]", "A")


class Published(NamedTuple):
    text: str
    length: int
    taken: int  # M-cycles, with the condition true if there is one
    not_taken: int
    flags: str


def _read_main_table():
    lines = (Path(__file__).parent / "opcode_table.txt").read_text().splitlines()
    entries = "; ".join(line for line in lines if not line.startswith("#")).split("; ")
    table = []
    for entry in entries:
        if entry == "--":
            table.append(None)
            continue
        text, length, ticks, flags = re.fullmatch(r"(.+) \[(\d),([\d/]+),(.{4})\]", entry).groups()
        ticks = [int(n) // 4 for n in ticks.split("/")]
        table.append(Published(text, int(length), ticks[0], ticks[-1], flags))
    return table


def _prefixed_table():
    """The $CB opcodes, from the second table on the same page.

    There, each block of eight has registers in the order of REGISTERS. All take
    8 ticks, or 16 for [HL], apart from BIT n, [HL] which takes 12.
    """
    rows = [(name, "Z00C", 4) for name in ("RLC", "RRC", "RL", "RR", "SLA", "SRA")]
    rows += [("SWAP", "Z000", 4), ("SRL", "Z00C", 4)]
    rows += [(f"BIT {bit},", "Z01-", 3) for bit in range(8)]
    rows += [(f"RES {bit},", "----", 4) for bit in range(8)]
    rows += [(f"SET {bit},", "----", 4) for bit in range(8)]
    table = []
    for name, flags, at_hl in rows:
        for register in REGISTERS:
            cycles = at_hl if register == "[HL]" else 2
            table.append(Published(f"{name} {register}", 2, cycles, cycles, flags))
    return table


MAIN = _read_main_table()
PREFIXED = _prefixed_table()

_ENCODING = {op.text: bytes([i]) for i, op in enumerate(MAIN) if op}
_ENCODING.update({op.text: bytes([0xCB, i]) for i, op in enumerate(PREFIXED)})
_VALUE = re.compile(r"\$[0-9A-F]+|-?\b\d+\b|\b[a-z]\w*")


def assemble(source):
    """A small two-pass assembler.

    Mnemonics are upper case and spelled as in the table; labels are lower case.
    Also: `.org address`, `.nops count` and `.db byte, ...`. A comment starts with #.
    """
    labels = {}
    for final in (False, True):  # the first pass only finds out where the labels are
        output = bytearray()
        for line in source.splitlines():
            line = line.split("#")[0].strip()
            if match := re.match(r"([a-z]\w*):\s*", line):
                labels[match[1]] = len(output)
                line = line[match.end():]
            if line:
                output += _assemble_line(line, len(output), labels if final else None)
    return bytes(output)


def _number(token, labels):
    if token[0] == "$":
        return int(token[1:], 16)
    if token[0].isalpha():
        return labels[token] if labels is not None else 0
    return int(token)


def _assemble_line(line, address, labels):
    if line.startswith("."):
        name, _, rest = line.partition(" ")
        numbers = [_number(part.strip(), labels) for part in rest.split(",")]
        if name == ".db":
            return bytes(numbers)
        if name == ".nops":
            return bytes(numbers[0])
        if name == ".org" and numbers[0] >= address:
            return bytes(numbers[0] - address)
        raise SyntaxError(line)
    if line in _ENCODING:
        return _ENCODING[line]
    match = _VALUE.search(line)
    if match:
        value = _number(match[0], labels)
        for kind in ("n8", "a8", "e8", "n16", "a16"):
            opcode = _ENCODING.get(line[:match.start()] + kind + line[match.end():])
            if opcode is None:
                continue
            if line.startswith("JR"):
                value = (value - address - 2 + 0x8000) % 0x10000 - 0x8000  # may wrap past $FFFF
                if labels is not None and not -128 <= value <= 127:
                    raise SyntaxError(f"too far: {line}")
            size = 2 if kind.endswith("16") else 1
            return opcode + (value & (1 << 8 * size) - 1).to_bytes(size, "little")
    raise SyntaxError(line)


class FlatMemory:
    """64 KiB of plain RAM that writes down what happens on the bus each M-cycle."""

    def __init__(self):
        self.data = bytearray(0x10000)
        self.timer = Timer()
        self.log = []

    def tick(self):
        self.log.append(("idle",))

    def read(self, address):
        self.log[-1] = ("read", address)
        return self.data[address]

    def write(self, address, value):
        self.log[-1] = ("write", address, value)
        self.data[address] = value

    def pending_interrupts(self):
        return 0


def flat_cpu(code=b"", at=0, **registers):
    """A CPU on FlatMemory with `code` placed at PC and any registers set by name."""
    cpu = CPU(FlatMemory())
    cpu.memory.data[at:at + len(code)] = code
    cpu.PC = at
    for name, value in registers.items():
        setattr(cpu, name, value)
    return cpu


def run_program(source, max_cycles=1_000_000, **registers):
    """Assemble and run on the real memory map. Returns (cpu, reason for stopping)."""
    cpu = CPU()
    cpu.load_rom(assemble(source))
    for name, value in registers.items():
        setattr(cpu, name, value)
    return cpu, cpu.run(max_cycles)
