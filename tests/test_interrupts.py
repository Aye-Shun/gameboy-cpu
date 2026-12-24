"""Interrupts, EI, HALT and STOP. The rules come from Pan Docs:
https://gbdev.io/pandocs/Interrupts.html and https://gbdev.io/pandocs/halt.html
"""

import unittest

from gameboy import CPU
from gameboy.cpu import HALTED, LIMIT, LOOPING, RUNNING, STOPPED

from .helpers import assemble, run_program

IF, IE = 0xFF0F, 0xFFFF


def machine(code, at=0x0200, requested=0, enabled=0, ime=False):
    cpu = CPU()
    cpu.load_rom(assemble(code), at)
    cpu.SP = 0xD000
    cpu.ime = ime
    cpu.memory.write(IF, requested)
    cpu.memory.write(IE, enabled)
    return cpu


def pushed(cpu):
    return cpu.memory.read(cpu.SP) | cpu.memory.read(cpu.SP + 1) << 8


class DispatchTest(unittest.TestCase):
    def test_every_combination(self):
        """All 2 x 32 x 32 values of IME, IE and IF."""
        for ime in (False, True):
            for enabled in range(32):
                for requested in range(32):
                    cpu = machine("NOP", requested=requested, enabled=enabled, ime=ime)
                    used = cpu.step()
                    ready = [bit for bit in range(5) if enabled & requested & 2**bit]
                    if ime and ready:
                        self.assertEqual((used, cpu.PC), (5, 0x40 + 8 * ready[0]))
                        self.assertEqual((cpu.SP, pushed(cpu)), (0xCFFE, 0x0200))
                        self.assertFalse(cpu.ime)
                        self.assertEqual(cpu.memory.read(IF), 0xE0 | requested - 2 ** ready[0])
                    else:
                        self.assertEqual((used, cpu.PC, cpu.SP), (1, 0x0201, 0xD000))
                        self.assertEqual(cpu.ime, ime)
                        self.assertEqual(cpu.memory.read(IF), 0xE0 | requested)

    def test_five_cycles_wherever_the_clock_is(self):
        cpu = machine("NOP\nNOP", requested=4, enabled=4)
        cpu.step()
        cpu.ime = True
        self.assertEqual((cpu.step(), cpu.cycles), (5, 6))

    def test_unused_bits_do_nothing(self):
        cpu = machine("NOP", requested=0xE0, enabled=0xE0, ime=True)
        cpu.step()
        self.assertEqual(cpu.PC, 0x0201)


class EnableTest(unittest.TestCase):
    def steps(self, code, count):
        cpu = machine(code, requested=4, enabled=4)
        for _ in range(count):
            cpu.step()
        return cpu

    def test_ei_waits_for_one_instruction(self):
        self.assertEqual(self.steps("EI\nNOP\nNOP", 2).PC, 0x0202)
        cpu = self.steps("EI\nNOP\nNOP", 3)
        self.assertEqual((cpu.PC, pushed(cpu)), (0x50, 0x0202))

    def test_ei_then_di_lets_nothing_in(self):
        self.assertEqual(self.steps("EI\nDI\nNOP\nNOP", 4).PC, 0x0204)

    def test_repeated_ei_does_not_restart_the_wait(self):
        self.assertEqual(pushed(self.steps("EI\nEI\nEI\nEI", 3)), 0x0202)

    def test_ei_then_ret_runs_the_ret(self):
        cpu = machine("EI\nRET", requested=4, enabled=4)
        cpu.memory.write(0xD000, 0x34)
        cpu.memory.write(0xD001, 0x12)
        for _ in range(3):
            cpu.step()
        self.assertEqual((cpu.PC, pushed(cpu)), (0x50, 0x1234))

    def test_reti_has_no_delay(self):
        cpu = machine("RETI", requested=4, enabled=4)
        cpu.memory.write(0xD001, 0x12)
        cpu.step()
        self.assertTrue(cpu.ime)
        cpu.step()
        self.assertEqual((cpu.PC, pushed(cpu)), (0x50, 0x1200))


class HaltTest(unittest.TestCase):
    def test_sleeps_until_an_interrupt_then_handles_it(self):
        cpu = machine("HALT\nINC B", enabled=4, ime=True)
        cpu.step()
        self.assertEqual(cpu.state, HALTED)
        for _ in range(10):
            self.assertEqual(cpu.step(), 1)
        cpu.memory.write(IF, 8)  # requested but not enabled
        cpu.step()
        self.assertEqual(cpu.state, HALTED)
        cpu.memory.write(IF, 4)
        cpu.step()
        self.assertEqual((cpu.state, cpu.PC, pushed(cpu), cpu.B), (RUNNING, 0x50, 0x0201, 0))

    def test_wakes_without_a_handler_when_ime_is_off(self):
        cpu = machine("HALT\nINC B\nINC B", enabled=4)
        cpu.step()
        cpu.step()
        self.assertEqual(cpu.state, HALTED)
        cpu.memory.write(IF, 4)
        cpu.step()
        cpu.step()
        self.assertEqual((cpu.PC, cpu.B, cpu.SP), (0x0203, 2, 0xD000))
        self.assertEqual(cpu.memory.read(IF), 0xE4)

    def test_halt_bug_reads_the_next_byte_twice(self):
        cpu = machine("HALT\nINC B\nINC C", requested=4, enabled=4)
        for _ in range(4):
            cpu.step()
        self.assertEqual((cpu.B, cpu.C, cpu.PC), (2, 1, 0x0203))

    def test_halt_bug_with_an_operand(self):
        """LD B, $04 is 06 04. Read twice, the 06 becomes its own operand; then 04 is INC B."""
        cpu = machine("HALT\nLD B, $04", requested=4, enabled=4)
        cpu.step()
        cpu.step()
        self.assertEqual((cpu.B, cpu.PC), (6, 0x0202))
        cpu.step()
        self.assertEqual(cpu.B, 7)

    def test_halt_bug_before_rst(self):
        """RST pushes its own address, so returning runs it again."""
        cpu = machine("HALT\nRST $08", requested=4, enabled=4)
        cpu.step()
        cpu.step()
        self.assertEqual((cpu.PC, pushed(cpu)), (0x08, 0x0201))

    def test_ei_then_halt_returns_to_the_halt(self):
        for after, at in (("INC B", 0x0200), ("RST $08", 0x0200), ("INC B", 0xC200)):
            cpu = machine(f"EI\nHALT\n{after}", at=at, requested=4, enabled=4)
            for _ in range(3):
                cpu.step()
            self.assertEqual((cpu.PC, pushed(cpu)), (0x50, at + 1))
            cpu.PC, cpu.SP, cpu.ime = pushed(cpu), 0xD000, True  # as RETI would
            cpu.step()
            self.assertEqual(cpu.state, HALTED)


class StopTest(unittest.TestCase):
    def test_stop(self):
        cpu = machine("STOP 0\nINC B", at=0xC200)
        cpu.memory.timer.system_counter = 0x1234
        self.assertEqual(cpu.run(), STOPPED)
        self.assertEqual((cpu.PC, cpu.B, cpu.memory.read(0xFF04)), (0xC202, 0, 0))
        self.assertEqual(cpu.step(), 0)


class RunTest(unittest.TestCase):
    def test_halt_ends_the_run_only_when_nothing_can_wake_it(self):
        self.assertEqual(run_program("HALT")[1], HALTED)
        # The timer runs but its interrupt is not enabled, and the reverse.
        self.assertEqual(run_program("LD A, 5\nLDH [$07], A\nHALT")[1], HALTED)
        self.assertEqual(run_program("LD A, 4\nLDH [$FF], A\nHALT")[1], HALTED)
        cpu, reason = run_program("""
            LD A, 4
            LDH [$FF], A
            INC A
            LDH [$07], A
            HALT
            INC B
            LDH [$07], A
            XOR A, A
            LDH [$FF], A
            HALT
        """)
        self.assertEqual((reason, cpu.B), (HALTED, 1))

    def test_every_interrupt_can_end_a_halt(self):
        for bit in range(5):
            cpu = machine("HALT\nINC B\nHALT", enabled=2**bit)
            cpu.step()
            cpu.memory.write(IF, 2**bit)
            cpu.step()
            self.assertEqual(cpu.B, 1)
            # Still pending, so the next HALT does not stop either.
            self.assertEqual(cpu.run(100), LIMIT)

    def test_every_interrupt_can_end_a_jump_to_itself(self):
        for bit in range(5):
            cpu = machine("EI\nhere: JR here", at=0, requested=2**bit, enabled=2**bit)
            self.assertEqual(cpu.run(1 + 3 + 5), LIMIT)
            self.assertEqual(cpu.PC, 0x40 + 8 * bit)

    def test_jump_to_itself(self):
        self.assertEqual(run_program("here: JR here")[1], LOOPING)
        self.assertEqual(run_program("NOP\nhere: JP here")[1], LOOPING)
        self.assertEqual(run_program("EI\nhere: JR here")[1], LOOPING)

    def test_jump_to_itself_that_an_interrupt_ends(self):
        cpu, reason = run_program("""
            LD SP, $D000
            JP start
            .org $50
            INC B
            again: NOP
            JR again
            start:
            LD A, 4
            LDH [$FF], A
            LDH [$07], A
            EI
            here: JR here
        """, max_cycles=300_000)
        self.assertEqual((cpu.B, reason), (1, LIMIT))

    def test_other_loops_run_out_of_cycles(self):
        cpu, reason = run_program("here: NOP\nJR here", max_cycles=1000)
        self.assertEqual(reason, LIMIT)
        self.assertIn(cpu.cycles, range(1000, 1006))
