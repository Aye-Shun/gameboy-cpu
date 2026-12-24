"""DIV and TIMA.

Both come from one free-running counter. DIV is its top eight bits. TIMA goes
up whenever a chosen lower bit of it changes from 1 to 0, so resetting DIV or
switching TAC can also move TIMA. The counter here counts M-cycles, which
makes it 14 bits wide instead of the 16 it has in clock ticks.
"""

# Which counter bit drives TIMA for each value of TAC's low two bits.
# Bit 7 falls every 256 M-cycles, bit 1 every 4, and so on.
CLOCK_BITS = (7, 1, 3, 5)

IDLE, OVERFLOWED, RELOADING = range(3)


class Timer:
    def __init__(self):
        self.system_counter = 0
        self.tima = 0
        self.tma = 0
        self.tac = 0
        # TIMA stays at 0 for one cycle after overflowing. TMA is copied in
        # during the next one, which is also when the interrupt is requested.
        self._reload = IDLE

    @property
    def divider(self):
        return self.system_counter >> 6

    def tick(self):
        """Advance one M-cycle. Returns True when the timer interrupt fires."""
        self.system_counter = counter = (self.system_counter + 1) & 0x3FFF
        fired = False
        if self._reload:
            if self._reload == OVERFLOWED:
                self.tima = self.tma
                self._reload = RELOADING
                fired = True
            else:
                self._reload = IDLE
        # A bit has just fallen when it and everything below it are zero.
        if self.tac & 4 and not counter & ((2 << CLOCK_BITS[self.tac & 3]) - 1):
            self._increment()
        return fired

    def _increment(self):
        self.tima = (self.tima + 1) & 0xFF
        if self.tima == 0:
            self._reload = OVERFLOWED

    def _signal(self):
        """The input that TIMA watches for a falling edge."""
        return self.tac & 4 and self.system_counter >> CLOCK_BITS[self.tac & 3] & 1

    def reset_divider(self):
        if self._signal():
            self._increment()
        self.system_counter = 0

    def write_tac(self, value):
        before = self._signal()
        self.tac = value & 0x07
        if before and not self._signal():
            self._increment()

    def write_tima(self, value):
        if self._reload != RELOADING:  # the reload wins if both happen at once
            self.tima = value
            self._reload = IDLE

    def write_tma(self, value):
        self.tma = value
        if self._reload == RELOADING:
            self.tima = value
