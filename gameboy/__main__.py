"""Command line: python3 -m gameboy run|disasm|play|picture ..."""

import argparse
import sys
from pathlib import Path

from .cpu import HALTED, LIMIT, LOCKED, LOOPING, STOPPED, CPU
from .disasm import decode, disassemble
from .screen import to_png

REASONS = {
    HALTED: "halted, and no interrupt can wake it",
    STOPPED: "stopped by STOP",
    LOCKED: "locked up on an illegal opcode",
    LOOPING: "reached a jump to itself",
    LIMIT: "ran out of cycles",
}


def hex_bytes(text):
    try:
        return bytes.fromhex(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not hex bytes: {text!r}") from None


def positive(text):
    value = int(text)
    if value < 1:
        raise ValueError
    return value


def registers(cpu):
    flags = "".join(name if cpu.F & bit else "-" for name, bit in zip("ZNHC", (0x80, 0x40, 0x20, 0x10)))
    return (
        f"A={cpu.A:02X} F={flags} BC={cpu.B:02X}{cpu.C:02X} DE={cpu.D:02X}{cpu.E:02X} "
        f"HL={cpu.H:02X}{cpu.L:02X} SP={cpu.SP:04X} PC={cpu.PC:04X}"
    )


def trace_step(cpu):
    """Print what the next step will do.

    An interrupt requested during the next fetch still gets in first. When that
    happens the instruction is listed here, and again after the handler returns.
    """
    pending = cpu.memory.pending_interrupts()
    if cpu.state == HALTED and not pending:
        return
    if cpu.ime and pending:
        print(f"{cpu.PC:04X}            (interrupt)")
        return
    length, text = decode(cpu.memory.read, cpu.PC)
    code = " ".join(f"{cpu.memory.read((cpu.PC + i) & 0xFFFF):02X}" for i in range(length))
    print(f"{cpu.PC:04X}  {code:<8}  {text:<16}  {registers(cpu)}")


def insert_cartridge(program):
    if len(program) > 0x8000:
        raise ValueError("ROMs over 32 KiB need bank switching, which is not supported")
    cpu = CPU()
    cpu.load_rom(program)
    cpu.skip_boot_rom()
    return cpu


def run(args, program):
    if args.rom:
        cpu = insert_cartridge(program)
    else:
        cpu = CPU()
        cpu.load_rom(program)
    reason = cpu.run(args.max_cycles, on_step=trace_step if args.trace else None)
    if cpu.memory.serial_output:
        print(cpu.memory.serial_output.decode("latin-1").rstrip("\n"))
    print(f"{REASONS[reason]} after {cpu.cycles} cycles")
    print(registers(cpu))
    return 0 if reason in (HALTED, LOOPING) else 1


def disasm(args, program):
    for address, code, text in disassemble(program):
        print(f"{address:04X}  {code.hex(' ').upper():<8}  {text}")
    return 0


def play(args, program):
    cpu = insert_cartridge(program)
    try:
        from .window import play as open_window
    except ImportError:
        raise ValueError("this Python has no tkinter, which the window needs") from None
    open_window(cpu, args.scale)
    return 0


def picture(args, program):
    cpu = insert_cartridge(program)
    for _ in range(args.frames):
        cpu.run_frame()
    args.output.write_bytes(to_png(cpu.memory.screen.pixels, args.scale))
    print(f"{args.output}: the screen after {args.frames} frames")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m gameboy", description="Run or read Game Boy machine code.")
    commands = parser.add_subparsers(required=True, metavar="command")

    program = argparse.ArgumentParser(add_help=False)
    source = program.add_mutually_exclusive_group(required=True)
    source.add_argument("file", nargs="?", type=Path, help="file of raw machine code")
    source.add_argument("--hex", type=hex_bytes, metavar="BYTES", help='the program itself, such as "06 2A 04 76"')

    command = commands.add_parser("run", parents=[program], help="run a program and print the registers")
    command.add_argument("--rom", action="store_true", help="start at $0100, the way a cartridge does")
    command.add_argument("--trace", action="store_true", help="print each instruction before it runs")
    command.add_argument(
        "--max-cycles", type=positive, default=1_000_000, metavar="N",
        help="give up after N M-cycles (default 1000000, about one second of Game Boy time)",
    )
    command.set_defaults(handler=run)

    command = commands.add_parser("disasm", parents=[program], help="list a program's instructions")
    command.set_defaults(handler=disasm)

    rom = argparse.ArgumentParser(add_help=False)
    rom.add_argument("file", type=Path, help="cartridge ROM, up to 32 KiB")
    rom.add_argument("--scale", type=positive, default=3, metavar="N", help="size of a pixel (default 3)")

    command = commands.add_parser(
        "play", parents=[rom], help="play a ROM in a window",
        description="Arrow keys, X for A, Z for B, Return for Start, Backspace for Select. Escape quits.",
    )
    command.set_defaults(handler=play, hex=None)

    command = commands.add_parser("picture", parents=[rom], help="save the screen as a PNG")
    command.add_argument("output", type=Path, help="where to save it")
    command.add_argument("--frames", type=positive, default=60, metavar="N", help="run this many first (default 60)")
    command.set_defaults(handler=picture, hex=None)

    args = parser.parse_args(argv)
    try:
        data = args.file.read_bytes() if args.hex is None else args.hex
        return args.handler(args, data)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
