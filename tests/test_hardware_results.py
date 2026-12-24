"""Experiments whose answers were measured on real Game Boys.

Mooneye Test Suite (https://github.com/Gekkio/mooneye-test-suite, MIT licence,
Copyright (c) 2014-2022 Joonas Javanainen) is a set of small programs with the
register values that real consoles produce. These need only the CPU and timer.
The timed instruction sequences and expected values follow its sources; the setup
around them is my own, and the ROMs themselves are not used here.
"""

import unittest

from .helpers import run_program

# Every program ends in HALT with interrupts disabled, which stops run().
START = """
    DI
    XOR A, A
    LDH [$FF], A
    LDH [$0F], A
    LDH [$04], A
"""


class HardwareResultsTest(unittest.TestCase):
    def check(self, source, max_cycles=100_000, **expected):
        cpu, reason = run_program(source, max_cycles)
        self.assertEqual(reason, "halted")
        self.assertEqual({name: getattr(cpu, name) for name in expected}, expected)

    # Timer

    def test_div_timing(self):
        self.check("""
            LD HL, $FF04
            XOR A, A
            LD [HL], A
            .nops 61
            LD A, [HL]
            LD B, A
            .nops 27
            XOR A, A
            LD [HL], A
            .nops 61
            LD A, [HL]
            LD C, A
            XOR A, A
            LD [HL], A
            .nops 62
            LD A, [HL]
            LD D, A
            HALT
        """, B=0, C=0, D=1)

    def start_timer(self, tac, value):
        return START + f"""
            LD B, {value}
            LD H, $7F
            LD A, B
            LDH [$05], A
            LDH [$06], A
            LD A, {tac}
            LDH [$07], A
        """

    def test_tim01_and_tim11(self):
        for tac, nops, d, e in ((5, 12, 0x08, 0x09), (7, 60, 0x04, 0x05)):
            self.check(self.start_timer(tac, 4) + f"""
                XOR A, A
                LDH [$04], A
                LD A, B
                LDH [$05], A
                XOR A, A
                LDH [$04], A
                .nops {nops}
                LDH A, [$05]
                LD D, A
                LD A, B
                LDH [$05], A
                XOR A, A
                LDH [$04], A
                LD A, B
                LDH [$05], A
                XOR A, A
                LDH [$04], A
                .nops {nops + 1}
                LDH A, [$05]
                LD E, A
                HALT
            """, D=d, E=e)

    def test_tim00_div_trigger(self):
        self.check(self.start_timer(4, 4) + """
            LD A, B
            LDH [$04], A
            LDH [$05], A
            .nops 121
            LDH [$04], A
            LDH A, [$05]
            LD D, A
            LD A, B
            LDH [$05], A
            NOP
            LDH [$04], A
            LDH [$05], A
            .nops 122
            LDH [$04], A
            LDH A, [$05]
            LD E, A
            HALT
        """, D=0x04, E=0x05)

    def test_tim01_div_trigger(self):
        self.check(self.start_timer(5, 4) + """
            LD A, B
            LDH [$04], A
            LDH [$05], A
            LDH [$04], A
            LDH [$04], A
            LDH [$04], A
            LDH [$04], A
            LDH [$04], A
            LDH A, [$05]
            LD D, A
            LD A, B
            LDH [$05], A
            LDH [$04], A
            LDH [$05], A
            LDH [$04], A
            LDH [$04], A
            LDH [$04], A
            LDH [$04], A
            LDH [$04], A
            NOP
            LDH A, [$05]
            LD E, A
            HALT
        """, D=0x0A, E=0x0B)

    def test_tim10_div_trigger(self):
        blocks = "".join(
            f"""
            LD A, B
            LDH [$05], A
            LDH [$04], A
            NOP
            LDH [$05], A
            NOP
            LDH [$04], A
            .nops {nops}
            LDH A, [$05]
            LD {register}, A
            """
            for nops, register in ((12, "D"), (13, "E"))
        )
        self.check(self.start_timer(6, 4) + blocks + "HALT", D=0x05, E=0x06)

    RESTART = """
        LD A, B
        LDH [$05], A
        LDH [$04], A
        LDH [$05], A
        LDH [$04], A
    """

    def test_tima_reload(self):
        blocks = "".join(
            f"{self.RESTART}\n.nops {nops}\nLDH A, [$05]\nLD {register}, A\n"
            for nops, register in ((28, "D"), (29, "E"), (30, "C"), (60, "H"), (61, "L"), (62, "B"))
        )
        self.check(self.start_timer(6, 0xFE) + blocks + "HALT", B=0xFE, C=0xFE, D=0xFF, E=0, H=0xFF, L=0)

    def test_tima_write_reloading(self):
        blocks = "".join(
            f"{self.RESTART}\nLD A, H\n.nops {nops}\nLDH [$05], A\nLDH A, [$05]\nLD {register}, A\n"
            for nops, register in ((27, "D"), (28, "E"), (29, "C"), (30, "L"))
        )
        self.check(self.start_timer(6, 0xFE) + blocks + "HALT", C=0xFE, D=0x80, E=0x7F, L=0x7F)

    def test_tma_write_reloading(self):
        blocks = "".join(
            f"LD A, B\nLDH [$06], A\n{self.RESTART}\nLD A, H\n.nops {nops}\n"
            f"LDH [$06], A\nLDH A, [$05]\nLD {register}, A\n"
            for nops, register in ((28, "D"), (29, "E"), (30, "C"), (31, "L"))
        )
        self.check(self.start_timer(6, 0xFE) + blocks + "HALT", C=0xFE, D=0x7F, E=0x7F, L=0xFE)

    def test_rapid_toggle(self):
        """Turning the timer on and off moves TIMA too. An interrupt ends the loop.

        This one also pins down when interrupts are checked: looking before the
        opcode fetch instead of after it gives C=$D8.
        """
        self.check("""
            LD SP, $D000
            JP start
            .org $50
            HALT
            start:
            LD A, 4
            LDH [$FF], A
            XOR A, A
            LDH [$0F], A
            LDH [$04], A
            LD A, $F0
            LDH [$05], A
            LD A, 4
            LDH [$07], A
            LD BC, $FFFF
            EI
            loop:
            LD A, 4
            LDH [$07], A
            LD A, 0
            LDH [$07], A
            DEC BC
            LD A, C
            OR A, B
            JR NZ, loop
            HALT
        """, B=0xFF, C=0xD9)

    # Interrupts

    def test_intr_timing(self):
        measure = """
            EI
            LD HL, {after}
            XOR A, A
            LD [BC], A
            .nops {nops}
            LD A, 8
            LDH [$0F], A
            HALT
            {after}: LD A, [BC]
            LD {register}, A
        """
        self.check(
            """
            LD SP, $D000
            JP start
            .org $58
            JP HL
            start:
            LD BC, $FF04
            LD A, 8
            LDH [$FF], A
            """
            + measure.format(nops=50, after="first", register="D")
            + measure.format(nops=51, after="second", register="E")
            + "HALT", D=0, E=1)

    def test_ei_sequence(self):
        self.check("""
            LD SP, $D000
            JP start
            .org $58
            POP BC
            HALT
            start:
            LD A, 8
            LD [$FF0F], A
            LD [$FFFF], A
            XOR A, A
            LD B, A
            LD C, A
            JP test
            .org $1A0
            test:
        """ + "EI\n" * 18 + "HALT", B=0x01, C=0xA2)

    def test_ei_timing(self):
        self.check("""
            LD SP, $D000
            JP start
            .org $58
            INC E
            HALT
            start:
            LD A, 8
            LD [$FF0F], A
            LD [$FFFF], A
            EI
            INC B
            INC B
            INC B
            HALT
        """, B=1, E=1)

    def test_reti_intr_timing(self):
        self.check("""
            LD SP, $D000
            JP start
            .org $40
            INC D
            RETI
            .org $58
            INC E
            HALT
            start:
            LD A, 9
            LD [$FF0F], A
            LD [$FFFF], A
            EI
            INC B
            INC B
            HALT
        """, B=1, D=1, E=1)

    def test_if_ie_registers(self):
        self.check("""
            LD SP, $D000
            JP start
            .org $58
            INC E
            RETI
            start:
            EI
            LD HL, $FF0F
            LD A, 8
            LD [HL], A
            .nops 64
            LD B, E
            LD A, [HL]
            LD C, A
            LD HL, $FFFF
            LD A, 8
            LD [HL], A
            .nops 64
            LD D, E
            LD HL, $FF0F
            LD A, [HL]
            LD E, A
            HALT
        """, B=0x00, C=0xE8, D=0x01, E=0xE0)

    # The stack overlaps the IE register, so pushing PC changes which interrupts
    # are enabled. D records which handler ran, E the final value of IF.
    IE_PUSH = """
        JP HL             # $0000, where a cancelled interrupt ends up
        .org $40
        LD D, $40
        JP HL
        .org $48
        LD D, $48
        JP HL
        .org $50
        LD D, $50
        JP HL
        .org $58
        LD D, $58
        JP HL
        .org $100
        start:
        LD HL, done
        LD A, {requested}
        LDH [$0F], A
        LD A, {enabled}
        LDH [$FF], A
        LD SP, {sp}
        EI
        JP wait
        .org $235
        wait: .nops 4
        LD D, $EE
        done:
        LDH A, [$0F]
        LD E, A
        LD A, 0
        LDH [$FF], A
        HALT
    """

    def test_ie_push(self):
        for requested, enabled, sp, handler, flags in (
            (4, 4, "$0000", 0x00, 0xE4),  # high byte $02 clears IE: cancelled, IF kept
            (8, 8, "$0001", 0x58, 0xE0),  # low byte $35 clears it too late
            (3, 3, "$0000", 0x48, 0xE1),  # high byte leaves only the second interrupt
        ):
            source = self.IE_PUSH.format(requested=requested, enabled=enabled, sp=sp)
            with self.subTest(requested=requested, sp=sp):
                cpu, reason = run_program(source, PC=0x100)
                self.assertEqual(reason, "halted")
                self.assertEqual((cpu.D, cpu.E, cpu.ime), (handler, flags, False))
