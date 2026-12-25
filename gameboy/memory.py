"""The memory map, and the devices that programs reach through it.

There is no sound. Its registers read as $FF and ignore writes, like
unconnected addresses do.
"""

from .joypad import Joypad
from .screen import DMA, STAT_INTERRUPT, VBLANK_INTERRUPT, Screen
from .timer import Timer

TIMER_INTERRUPT = 0x04
SERIAL_INTERRUPT = 0x08
JOYPAD_INTERRUPT = 0x10

IF, IE = 0xFF0F, 0xFFFF
P1 = 0xFF00
SB, SC = 0xFF01, 0xFF02
DIV, TIMA, TMA, TAC = 0xFF04, 0xFF05, 0xFF06, 0xFF07
SCREEN = 0xFF40  # the first of twelve registers

SERIAL_CYCLES = 1024  # 8 bits at 8192 Hz


class Memory:
    def __init__(self):
        self.data = bytearray(0x10000)
        self.timer = Timer()
        self.screen = Screen(self.data)
        self.joypad = Joypad()
        self.interrupt_flags = 0
        self.serial_output = bytearray()  # every byte a program has sent
        self._serial_data = 0
        self._serial_control = 0
        self._serial_cycles_left = 0

    def load(self, data, start=0):
        if not 0 <= start <= start + len(data) <= 0xE000:
            raise ValueError("a program has to fit between $0000 and $DFFF")
        self.data[start:start + len(data)] = data

    def skip_boot_rom(self):
        self.timer.system_counter = 0xAB << 6
        self.interrupt_flags = 0x01
        self.joypad.select = 0
        self.screen.skip_boot_rom()

    def tick(self):
        """Advance the devices by one M-cycle."""
        if self.timer.tick():
            self.interrupt_flags |= TIMER_INTERRUPT
        screen = self.screen
        if screen.on:
            screen.wait -= 1
            if not screen.wait:
                self.interrupt_flags |= screen.advance()
        if self._serial_cycles_left:
            self._serial_cycles_left -= 1
            if not self._serial_cycles_left:
                self._serial_data = 0xFF  # nobody is on the other end
                self._serial_control &= 0x7F
                self.interrupt_flags |= SERIAL_INTERRUPT

    def press(self, button):
        """Returns whether the program could see it, which also interrupts it."""
        seen = self.joypad.press(button)
        if seen:
            self.interrupt_flags |= JOYPAD_INTERRUPT
        return seen

    # Interrupts

    def pending_interrupts(self):
        """Interrupts that are both requested and enabled, as a bit mask."""
        return self.data[IE] & self.interrupt_flags & 0x1F

    def acknowledge(self, interrupt):
        self.interrupt_flags &= ~interrupt

    def interrupt_possible(self):
        """Whether an enabled interrupt is pending or will be if time passes."""
        running = 0
        if self.timer.tac & 4:
            running |= TIMER_INTERRUPT
        if self.screen.on:
            running |= VBLANK_INTERRUPT | STAT_INTERRUPT
        if self._serial_cycles_left:
            running |= SERIAL_INTERRUPT
        return bool(self.data[IE] & (self.interrupt_flags | running) & 0x1F)

    # Reading and writing

    def read(self, address):
        if address < 0xE000 or address >= 0xFF80:  # ROM, RAM; high RAM and IE
            return self.data[address]
        if address < 0xFE00:  # echo of $C000-$DDFF
            return self.data[address - 0x2000]
        if address < 0xFEA0:  # sprite memory
            return self.data[address]
        if address < 0xFF00:  # unusable
            return 0x00
        return self._read_io(address)

    def write(self, address, value):
        if address < 0x8000:  # ROM
            return
        if address < 0xE000 or address >= 0xFF80:
            self.data[address] = value
        elif address < 0xFE00:
            self.data[address - 0x2000] = value
        elif address < 0xFEA0:
            self.data[address] = value
        elif address >= 0xFF00:
            self._write_io(address, value)

    def _read_io(self, address):
        # Register bits that do not exist read as 1.
        if SCREEN <= address < SCREEN + 12:
            return self.screen.read(address - SCREEN)
        if address == P1:
            return self.joypad.read()
        if address == SB:
            return self._serial_data
        if address == SC:
            return self._serial_control | 0x7E
        if address == DIV:
            return self.timer.divider
        if address == TIMA:
            return self.timer.tima
        if address == TMA:
            return self.timer.tma
        if address == TAC:
            return self.timer.tac | 0xF8
        if address == IF:
            return self.interrupt_flags | 0xE0
        return 0xFF

    def _write_io(self, address, value):
        if SCREEN <= address < SCREEN + 12:
            self.interrupt_flags |= self.screen.write(address - SCREEN, value)
            if address == SCREEN + DMA:
                self._copy_sprites(value << 8)
        elif address == P1:
            self.joypad.select = value & 0x30
        elif address == SB:
            self._serial_data = value
        elif address == SC:
            self._write_serial_control(value)
        elif address == DIV:
            self.timer.reset_divider()
        elif address == TIMA:
            self.timer.write_tima(value)
        elif address == TMA:
            self.timer.write_tma(value)
        elif address == TAC:
            self.timer.write_tac(value)
        elif address == IF:
            self.interrupt_flags = value & 0x1F

    def _copy_sprites(self, source):
        """Fill sprite memory. Real hardware needs 160 cycles for this."""
        for i in range(0xA0):
            self.data[0xFE00 + i] = self.read(source + i)

    def _write_serial_control(self, value):
        self._serial_control = value & 0x81
        self._serial_cycles_left = 0
        if self._serial_control == 0x81:  # start, using our own clock
            self.serial_output.append(self._serial_data)
            self._serial_cycles_left = SERIAL_CYCLES
