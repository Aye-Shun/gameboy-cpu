"""Plays Snake by itself, the way a person would: by looking and pressing buttons.

It reads the board out of screen memory, finds the shortest way to the food and
holds down the button for the first step. The tests and docs/record_snake.py use it.
"""

from collections import deque

from gameboy import CPU
from gameboy.joypad import DIRECTIONS

from .build import build

EMPTY, WALL, BODY, FOOD, HEAD = range(5)
STEPS = dict(zip(DIRECTIONS, (1, -1, -32, 32)))
MAP = 0x9800


class Player:
    def __init__(self):
        self.cpu = CPU()
        self.cpu.load_rom(build())
        self.cpu.skip_boot_rom()
        self.held = None

    def board(self):
        """Tile numbers by position on the 32-wide map, without the hidden part."""
        data = self.cpu.memory.data
        return {row * 32 + column: data[MAP + row * 32 + column] for row in range(18) for column in range(20)}

    def length(self):
        return sum(tile in (BODY, HEAD) for tile in self.board().values())

    def hold(self, button):
        if self.held and self.held != button:
            self.cpu.release(self.held)
        if button:
            self.cpu.press(button)
        self.held = button

    def choose(self):
        """The first step of the shortest way to the food, or any step that is safe."""
        board = self.board()
        head = next((at for at, tile in board.items() if tile == HEAD), None)
        if head is None:
            return None
        free = {name: head + step for name, step in STEPS.items() if board[head + step] in (EMPTY, FOOD)}
        queue, seen = deque((at, name) for name, at in free.items()), set(free.values())
        while queue:
            at, first = queue.popleft()
            if board[at] == FOOD:
                return first
            for step in STEPS.values():
                if at + step not in seen and board[at + step] in (EMPTY, FOOD):
                    seen.add(at + step)
                    queue.append((at + step, first))
        return next(iter(free), None)

    def frame(self):
        self.hold(self.choose())
        self.cpu.run_frame()
