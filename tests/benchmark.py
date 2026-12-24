"""How fast is it? Run with: python3 -m tests.benchmark"""

import sys
import time

from gameboy import CPU

from .helpers import assemble

REAL_SPEED = 4_194_304 / 4  # M-cycles per second

# Loads, arithmetic, a $CB opcode, the stack and a branch, going through RAM.
PROGRAM = assemble("""
    LD SP, $FFFE
    outer:
    LD HL, $C000
    LD B, 0
    inner:
    LD A, [HL]
    ADD A, B
    LD [HL+], A
    INC C
    RLC D
    PUSH BC
    POP BC
    DEC B
    JR NZ, inner
    JR outer
""")


def measure(cycles=2_000_000):
    """Returns (M-cycles, instructions) per second of processor time."""
    cpu = CPU()
    cpu.load_rom(PROGRAM)
    instructions = 0
    start = time.process_time()
    while cpu.cycles < cycles:
        cpu.step()
        instructions += 1
    seconds = time.process_time() - start
    return cpu.cycles / seconds, instructions / seconds


if __name__ == "__main__":
    runs = sorted(measure() for _ in range(5))
    cycles, instructions = runs[2]
    print(f"Python {sys.version.split()[0]}, median of 5 runs")
    print(f"{cycles / 1e6:.2f} million M-cycles and {instructions / 1e6:.2f} million instructions a second")
    print(f"{cycles / REAL_SPEED:.1f} times the speed of a Game Boy (slowest run {runs[0][0] / REAL_SPEED:.1f})")
