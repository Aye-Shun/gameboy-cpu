"""The eight buttons, which a program reads four at a time through $FF00."""

# In bit order. Bit 4 of the register picks the first group, bit 5 the second.
DIRECTIONS = ("right", "left", "up", "down")
ACTIONS = ("a", "b", "select", "start")


class Joypad:
    def __init__(self):
        self.select = 0x30  # a group is picked by writing 0 to its bit
        self.pressed = set()

    def read(self):
        low = 0x0F  # a pressed button reads as 0
        for bit, group in ((0x10, DIRECTIONS), (0x20, ACTIONS)):
            if not self.select & bit:
                for i, name in enumerate(group):
                    if name in self.pressed:
                        low &= ~(1 << i)
        return 0xC0 | self.select | low

    def press(self, name):
        """Returns whether the program could see it happen."""
        if name not in DIRECTIONS + ACTIONS:
            raise ValueError(f"no such button: {name!r}")
        before = self.read()
        self.pressed.add(name)
        return self.read() != before

    def release(self, name):
        self.pressed.discard(name)
