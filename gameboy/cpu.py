"""The SM83, the CPU in the original Game Boy.

There is no table of instruction timings here. Every memory access goes
through `_read` or `_write`, and each of those first lets the rest of the
machine run for one M-cycle (four clock ticks). `_idle` does the same for the
cycles in which the CPU is busy and leaves the bus alone. An instruction's
length is whatever its accesses add up to, and the timer sees each access at
the right moment.
"""

from .memory import Memory
from .opcodes import MAIN, PREFIXED
from .screen import FRAME_CYCLES

FLAG_Z = 0x80
FLAG_N = 0x40
FLAG_H = 0x20
FLAG_C = 0x10

# Positions in CPU.registers. These are the register numbers used inside the
# opcodes. Number 6 means "the byte at HL" there, which leaves slot 6 for F.
B, C, D, E, H, L, F, A = range(8)
AT_HL = 6

# The flag that each condition tests, and the state it wants: NZ, Z, NC, C.
CONDITIONS = ((FLAG_Z, False), (FLAG_Z, True), (FLAG_C, False), (FLAG_C, True))

RUNNING = "running"
HALTED = "halted"  # HALT: waiting for an interrupt
STOPPED = "stopped"  # STOP: waiting for a button
LOCKED = "locked"  # an illegal opcode hangs the real chip until power off
LOOPING = "looping"  # run() only: a jump to itself that nothing can interrupt
LIMIT = "limit"  # run() only: out of cycles


def _register(index, mask=0xFF):
    def get(cpu):
        return cpu.registers[index]

    def put(cpu, value):
        cpu.registers[index] = value & mask

    return property(get, put)


class CPU:
    A = _register(A)
    B = _register(B)
    C = _register(C)
    D = _register(D)
    E = _register(E)
    F = _register(F, 0xF0)  # the low four bits of F do not exist
    H = _register(H)
    L = _register(L)

    def __init__(self, memory=None):
        self.memory = Memory() if memory is None else memory
        self.registers = bytearray(8)
        self.SP = 0
        self.PC = 0
        self.cycles = 0  # M-cycles since the start
        self.state = RUNNING
        self.ime = False  # interrupt master enable
        self._ei_pending = False
        self._halt_bug = False

    # Running

    def load_rom(self, data, start=0x0000):
        """Copy a program into memory and point PC at it."""
        self.memory.load(data, start)
        self.PC = start

    def skip_boot_rom(self):
        """Set the state an original Game Boy has when a cartridge starts."""
        self.A, self.F = 0x01, FLAG_Z
        if self.memory.read(0x014D):  # header checksum
            self.F |= FLAG_H | FLAG_C
        self._set_r16(0, 0x0013)
        self._set_r16(1, 0x00D8)
        self._set_r16(2, 0x014D)
        self.SP = 0xFFFE
        self.PC = 0x0100
        self.memory.skip_boot_rom()

    def step(self):
        """Run one instruction or start one interrupt. Returns the M-cycles used."""
        before = self.cycles
        if self.state is not RUNNING:
            if self.state is not HALTED:
                return 0
            if not self.memory.pending_interrupts():
                self._idle()
                return 1
            # Any enabled interrupt ends HALT, even if IME is off.
            self.state = RUNNING

        # The check for interrupts comes after the fetch, not before it, so one
        # requested during that cycle still counts. The opcode is thrown away
        # and fetched again when the handler returns.
        opcode = self._read(self.PC)
        if self.ime and self.memory.pending_interrupts():
            self._interrupt()
            return self.cycles - before

        # EI takes effect after the instruction that follows it.
        enable_ime = self._ei_pending
        if self._halt_bug:
            self._halt_bug = False
        else:
            self.PC = (self.PC + 1) & 0xFFFF
        method, args = _MAIN_METHODS[opcode]
        method(self, *args)
        if enable_ime and self._ei_pending:
            self.ime = True
            self._ei_pending = False
        return self.cycles - before

    def run_frame(self):
        """Run for as long as the screen takes to draw one picture."""
        end = self.cycles + FRAME_CYCLES
        while self.cycles < end and self.step():
            pass

    def press(self, button):
        if self.memory.press(button) and self.state is STOPPED:
            self.state = RUNNING

    def release(self, button):
        self.memory.joypad.release(button)

    def run(self, max_cycles=1_000_000, on_step=None):
        """Step until nothing more can happen. Returns the reason for stopping.

        `on_step`, if given, is called with the CPU before each step.
        """
        end = self.cycles + max_cycles
        while self.cycles < end:
            if on_step:
                on_step(self)
            pc = self.PC
            used = self.step()
            if self.state is not RUNNING:
                if self.state is not HALTED or not self.memory.interrupt_possible():
                    return self.state
            elif self.PC == pc and used in (3, 4) and self.memory.read(pc) in (0x18, 0xC3):
                # JR (3 cycles) or JP (4) to its own address.
                if not (self.ime and self.memory.interrupt_possible()):
                    return LOOPING
        return LIMIT

    def _interrupt(self):
        """Call a handler: five cycles, counting the fetch that led here."""
        self.ime = False
        self._idle()
        self._push_byte(self.PC >> 8)
        # The vector is picked between the two pushes. If the first one landed
        # on the IE register it can change the choice, or leave nothing to run,
        # in which case the CPU jumps to 0.
        pending = self.memory.pending_interrupts()
        self._push_byte(self.PC & 0xFF)
        self._idle()
        if pending:
            lowest = pending & -pending
            self.memory.acknowledge(lowest)
            self.PC = 0x40 + 8 * (lowest.bit_length() - 1)
        else:
            self.PC = 0x0000

    # Bus access, one M-cycle each

    def _idle(self):
        self.cycles += 1
        self.memory.tick()

    def _read(self, address):
        self.cycles += 1
        self.memory.tick()
        return self.memory.read(address)

    def _write(self, address, value):
        self.cycles += 1
        self.memory.tick()
        self.memory.write(address, value)

    def _next_byte(self):
        value = self._read(self.PC)
        self.PC = (self.PC + 1) & 0xFFFF
        return value

    def _next_word(self):
        low = self._next_byte()
        return self._next_byte() << 8 | low

    def _next_signed(self):
        value = self._next_byte()
        return value - 256 if value > 127 else value

    def _push_byte(self, value):
        self.SP = (self.SP - 1) & 0xFFFF
        self._write(self.SP, value)

    def _pop_byte(self):
        value = self._read(self.SP)
        self.SP = (self.SP + 1) & 0xFFFF
        return value

    # Registers

    def _hl(self):
        return self.registers[H] << 8 | self.registers[L]

    def _get_r8(self, index):
        if index == AT_HL:
            return self._read(self._hl())
        return self.registers[index]

    def _set_r8(self, index, value):
        if index == AT_HL:
            self._write(self._hl(), value)
        else:
            self.registers[index] = value

    def _get_r16(self, index):
        """BC, DE, HL or SP."""
        if index == 3:
            return self.SP
        return self.registers[2 * index] << 8 | self.registers[2 * index + 1]

    def _set_r16(self, index, value):
        if index == 3:
            self.SP = value
        else:
            self.registers[2 * index] = value >> 8
            self.registers[2 * index + 1] = value & 0xFF

    def _set_flags(self, z, n, h, c):
        self.registers[F] = (
            (FLAG_Z if z else 0) | (FLAG_N if n else 0) | (FLAG_H if h else 0) | (FLAG_C if c else 0)
        )

    def _carry(self):
        return self.registers[F] >> 4 & 1

    def _condition(self, index):
        flag, wanted = CONDITIONS[index]
        return bool(self.registers[F] & flag) == wanted

    # 8-bit arithmetic. Each of these takes the operand; A is implied.

    def _add(self, value, carry=0):
        a = self.registers[A]
        total = a + value + carry
        self.registers[A] = total & 0xFF
        self._set_flags(total & 0xFF == 0, False, (a & 0xF) + (value & 0xF) + carry > 0xF, total > 0xFF)

    def _adc(self, value):
        self._add(value, self._carry())

    def _cp(self, value, carry=0):
        """Subtract for the flags alone. Returns the difference for _sub to keep."""
        a = self.registers[A]
        difference = (a - value - carry) & 0xFF
        self._set_flags(difference == 0, True, (a & 0xF) < (value & 0xF) + carry, a < value + carry)
        return difference

    def _sub(self, value):
        self.registers[A] = self._cp(value)

    def _sbc(self, value):
        self.registers[A] = self._cp(value, self._carry())

    def _and(self, value):
        self.registers[A] &= value
        self._set_flags(self.registers[A] == 0, False, True, False)

    def _xor(self, value):
        self.registers[A] ^= value
        self._set_flags(self.registers[A] == 0, False, False, False)

    def _or(self, value):
        self.registers[A] |= value
        self._set_flags(self.registers[A] == 0, False, False, False)

    _ALU = (_add, _adc, _sub, _sbc, _and, _xor, _or, _cp)

    def _op_alu_r8(self, operation, source):
        self._ALU[operation](self, self._get_r8(source))

    def _op_alu_n8(self, operation):
        self._ALU[operation](self, self._next_byte())

    def _op_inc_r8(self, index):
        value = (self._get_r8(index) + 1) & 0xFF
        self._set_r8(index, value)
        self._set_flags(value == 0, False, value & 0xF == 0, self._carry())

    def _op_dec_r8(self, index):
        value = (self._get_r8(index) - 1) & 0xFF
        self._set_r8(index, value)
        self._set_flags(value == 0, True, value & 0xF == 0xF, self._carry())

    def _op_daa(self):
        """Fix up A after adding or subtracting two numbers held as decimal digits."""
        a, flags = self.registers[A], self.registers[F]
        subtracted, carry = flags & FLAG_N, bool(flags & FLAG_C)
        correction = 0
        if flags & FLAG_H or (not subtracted and a & 0xF > 9):
            correction = 0x06
        if carry or (not subtracted and a > 0x99):
            correction |= 0x60
            carry = True
        a = (a - correction if subtracted else a + correction) & 0xFF
        self.registers[A] = a
        self._set_flags(a == 0, subtracted, False, carry)

    def _op_cpl(self):
        self.registers[A] ^= 0xFF
        self.registers[F] |= FLAG_N | FLAG_H

    def _op_scf(self):
        self.registers[F] = self.registers[F] & FLAG_Z | FLAG_C

    def _op_ccf(self):
        self.registers[F] = (self.registers[F] ^ FLAG_C) & (FLAG_Z | FLAG_C)

    # Rotates, shifts and single bits

    def _rotate(self, kind, value):
        carry_in = self._carry()
        carry = value & 1  # correct for every right shift
        if kind == 0:  # RLC
            result, carry = value << 1 | value >> 7, value >> 7
        elif kind == 1:  # RRC
            result = value >> 1 | value << 7
        elif kind == 2:  # RL
            result, carry = value << 1 | carry_in, value >> 7
        elif kind == 3:  # RR
            result = value >> 1 | carry_in << 7
        elif kind == 4:  # SLA
            result, carry = value << 1, value >> 7
        elif kind == 5:  # SRA keeps the sign bit
            result = value >> 1 | value & 0x80
        elif kind == 6:  # SWAP
            result, carry = value << 4 | value >> 4, 0
        else:  # SRL
            result = value >> 1
        result &= 0xFF
        self._set_flags(result == 0, False, False, carry)
        return result

    def _op_rotate_r8(self, kind, index):
        self._set_r8(index, self._rotate(kind, self._get_r8(index)))

    def _op_rotate_a(self, kind):
        """RLCA, RRCA, RLA and RRA: like the prefixed versions, but Z is always 0."""
        self.registers[A] = self._rotate(kind, self.registers[A])
        self.registers[F] &= ~FLAG_Z & 0xFF

    def _op_bit(self, bit, index):
        self._set_flags(not self._get_r8(index) >> bit & 1, False, True, self._carry())

    def _op_res(self, bit, index):
        self._set_r8(index, self._get_r8(index) & ~(1 << bit) & 0xFF)

    def _op_set(self, bit, index):
        self._set_r8(index, self._get_r8(index) | 1 << bit)

    # 16-bit arithmetic

    def _op_inc_r16(self, index):
        self._idle()
        self._set_r16(index, (self._get_r16(index) + 1) & 0xFFFF)

    def _op_dec_r16(self, index):
        self._idle()
        self._set_r16(index, (self._get_r16(index) - 1) & 0xFFFF)

    def _op_add_hl_r16(self, index):
        self._idle()
        hl, value = self._hl(), self._get_r16(index)
        total = hl + value
        self._set_r16(2, total & 0xFFFF)
        zero = self.registers[F] & FLAG_Z
        self._set_flags(zero, False, (hl & 0xFFF) + (value & 0xFFF) > 0xFFF, total > 0xFFFF)

    def _sp_plus_offset(self):
        """SP + e8. The carries come from the low byte, treating e8 as unsigned."""
        offset = self._next_signed()
        low, unsigned = self.SP & 0xFF, offset & 0xFF
        self._set_flags(False, False, (low & 0xF) + (unsigned & 0xF) > 0xF, low + unsigned > 0xFF)
        return (self.SP + offset) & 0xFFFF

    def _op_add_sp_e8(self):
        result = self._sp_plus_offset()
        self._idle()
        self._idle()
        self.SP = result

    def _op_ld_hl_sp_e8(self):
        self._set_r16(2, self._sp_plus_offset())
        self._idle()

    # Loads

    def _op_ld_r8_r8(self, target, source):
        self._set_r8(target, self._get_r8(source))

    def _op_ld_r8_n8(self, target):
        self._set_r8(target, self._next_byte())

    def _op_ld_r16_n16(self, target):
        self._set_r16(target, self._next_word())

    def _memory_operand(self, index):
        """The address in BC, DE or HL. The last two forms also step HL up or down."""
        if index < 2:
            return self._get_r16(index)
        address = self._hl()
        self._set_r16(2, (address + (1 if index == 2 else -1)) & 0xFFFF)
        return address

    def _op_ld_mem_a(self, index):
        self._write(self._memory_operand(index), self.registers[A])

    def _op_ld_a_mem(self, index):
        self.registers[A] = self._read(self._memory_operand(index))

    def _op_ld_a16_a(self):
        self._write(self._next_word(), self.registers[A])

    def _op_ld_a_a16(self):
        self.registers[A] = self._read(self._next_word())

    def _op_ldh_a8_a(self):
        self._write(0xFF00 | self._next_byte(), self.registers[A])

    def _op_ldh_a_a8(self):
        self.registers[A] = self._read(0xFF00 | self._next_byte())

    def _op_ldh_c_a(self):
        self._write(0xFF00 | self.registers[C], self.registers[A])

    def _op_ldh_a_c(self):
        self.registers[A] = self._read(0xFF00 | self.registers[C])

    def _op_ld_a16_sp(self):
        address = self._next_word()
        self._write(address, self.SP & 0xFF)
        self._write((address + 1) & 0xFFFF, self.SP >> 8)

    def _op_ld_sp_hl(self):
        self._idle()
        self.SP = self._hl()

    def _op_push(self, index):
        self._idle()
        if index == 3:
            high, low = self.registers[A], self.registers[F]
        else:
            high, low = self.registers[2 * index], self.registers[2 * index + 1]
        self._push_byte(high)
        self._push_byte(low)

    def _op_pop(self, index):
        low = self._pop_byte()
        high = self._pop_byte()
        if index == 3:
            self.registers[A], self.registers[F] = high, low & 0xF0
        else:
            self.registers[2 * index], self.registers[2 * index + 1] = high, low

    # Jumps and calls. The operand is read even when the condition fails.

    def _call(self, address):
        self._idle()
        self._push_byte(self.PC >> 8)
        self._push_byte(self.PC & 0xFF)
        self.PC = address

    def _op_jp(self):
        address = self._next_word()
        self._idle()
        self.PC = address

    def _op_jp_if(self, condition):
        address = self._next_word()
        if self._condition(condition):
            self._idle()
            self.PC = address

    def _op_jp_hl(self):
        self.PC = self._hl()

    def _op_jr(self):
        offset = self._next_signed()
        self._idle()
        self.PC = (self.PC + offset) & 0xFFFF

    def _op_jr_if(self, condition):
        offset = self._next_signed()
        if self._condition(condition):
            self._idle()
            self.PC = (self.PC + offset) & 0xFFFF

    def _op_call(self):
        self._call(self._next_word())

    def _op_call_if(self, condition):
        address = self._next_word()
        if self._condition(condition):
            self._call(address)

    def _op_rst(self, address):
        self._call(address)

    def _op_ret(self):
        low = self._pop_byte()
        high = self._pop_byte()
        self._idle()
        self.PC = high << 8 | low

    def _op_ret_if(self, condition):
        self._idle()
        if self._condition(condition):
            self._op_ret()

    def _op_reti(self):
        self._op_ret()
        self.ime = True  # no delay, unlike EI

    # Control

    def _op_nop(self):
        pass

    def _op_prefix(self):
        method, args = _PREFIXED_METHODS[self._next_byte()]
        method(self, *args)

    def _op_di(self):
        self.ime = False
        self._ei_pending = False

    def _op_ei(self):
        self._ei_pending = True

    def _op_halt(self):
        if self.ime or not self.memory.pending_interrupts():
            self.state = HALTED
        elif self._ei_pending:
            # EI just before HALT: the interrupt runs, then returns to the HALT.
            self.PC = (self.PC - 1) & 0xFFFF
        else:
            # The HALT bug: no halt, and PC fails to move past the next opcode.
            self._halt_bug = True

    def _op_stop(self):
        self.PC = (self.PC + 1) & 0xFFFF  # the second byte is skipped unread
        self.memory.timer.reset_divider()
        self.state = STOPPED

    def _op_illegal(self):
        self.state = LOCKED


def _resolve(table):
    return [(getattr(CPU, "_op_" + op.method), op.args) for op in table]


_MAIN_METHODS = _resolve(MAIN)
_PREFIXED_METHODS = _resolve(PREFIXED)
