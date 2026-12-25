import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from gameboy.__main__ import main

from .helpers import assemble, read_png


def call(*arguments):
    """Returns (exit status, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            status = main([str(argument) for argument in arguments])
        except SystemExit as error:
            status = error.code
    return status, out.getvalue(), err.getvalue()


class CommandLineTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "program.bin"

    def test_run(self):
        expected = (
            "halted, and no interrupt can wake it after 4 cycles\n"
            "A=00 F=---- BC=2B00 DE=0000 HL=0000 SP=0000 PC=0004\n"
        )
        self.assertEqual(call("run", "--hex", "06 2A 04 76"), (0, expected, ""))
        self.path.write_bytes(bytes.fromhex("062A0476"))
        self.assertEqual(call("run", self.path), (0, expected, ""))

    def test_disasm(self):
        expected = "0000  06 2A     LD B, $2A\n0002  04        INC B\n0003  76        HALT\n"
        self.assertEqual(call("disasm", "--hex", "06 2A 04 76"), (0, expected, ""))

    def test_trace_shows_interrupts_but_not_every_sleeping_cycle(self):
        code = assemble("""
            LD SP, $D000
            JP start
            .org $50
            LD B, 1
            LDH [C], A
            HALT
            start:
            LD C, $07
            LD A, 5
            LDH [C], A
            LDH [$FF], A
            XOR A, A
            EI
            HALT
        """)
        _, out, _ = call("run", "--trace", "--hex", code.hex())
        shown = [line[16:].split("  ")[0] for line in out.splitlines()[:-2]]
        self.assertEqual(shown[-6:], ["EI", "HALT", "(interrupt)", "LD B, $01", "LDH [C], A", "HALT"])

    def test_rom_starts_at_0100_and_prints_its_serial_output(self):
        self.path.write_bytes(assemble("""
            .org $100
            LD A, 72
            LDH [$01], A
            LD A, $81
            LDH [$02], A
            HALT
        """).ljust(0x8000, b"\0"))
        status, out, _ = call("run", "--rom", self.path)
        self.assertEqual((status, out.splitlines()[0]), (0, "H"))

    def test_programs_that_do_not_finish(self):
        self.assertEqual(call("run", "--hex", "D3")[0], 1)
        status, out, _ = call("run", "--hex", "00 18 FD", "--max-cycles", 100)
        self.assertEqual(status, 1)
        self.assertIn("ran out of cycles", out)

    def test_picture(self):
        """Set the palette so that color 0 comes out black."""
        self.path.write_bytes(assemble("""
            .org $100
            LD A, $FF
            LDH [$47], A
            stop: JR stop
        """))
        output = self.path.with_name("screen.png")
        self.assertEqual(call("picture", self.path, output, "--scale", 2, "--frames", 2)[0], 0)
        self.assertEqual(read_png(output.read_bytes()), (320, 288, b"\3" * 320 * 288))

    def test_mistakes(self):
        self.path.write_bytes(bytes(0x8001))
        for arguments, message in (
            (("play", self.path), "bank switching"),
            (("picture", self.path, "x.png"), "bank switching"),
            (("run", "--rom", self.path), "bank switching"),
            (("run", self.path.with_name("missing")), "No such file"),
            (("run", "--hex", "0"), "not hex"),
            (("run",), "required"),
            ((), "required"),
        ):
            status, _, err = call(*arguments)
            self.assertEqual(status, 2)
            self.assertIn(message, err)
