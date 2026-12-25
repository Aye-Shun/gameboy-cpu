# Game Boy CPU

The SM83, the processor in the original Game Boy, in plain Python, with enough of the machine around it to play a small game: the screen, buttons and timer. It keeps every register, flag and memory access right cycle by cycle, and runs at more than twice the speed of the real thing.

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/snake-dark.gif"><img src="docs/snake-light.gif" alt="Snake being played on a handheld, with the button being held shown in red. Beside it are the instructions the CPU is running to check the next tile, and its registers."></picture>

The game is [`examples/snake.asm`](examples/snake.asm), written for this project in Game Boy assembly. Here a [short script](examples/autoplay.py) is playing it by reading the screen and pressing buttons. [`docs/record_snake.py`](docs/record_snake.py) made the recording.

I started this in 2025 and got as far as 14 opcodes. The rest was added in December 2026.

## Try it

Python 3.11 or newer, nothing to install. To play, from this folder:

```sh
python3 -m gameboy play examples/snake.gb
```

Steer with the arrow keys. X and Z are A and B, Return is Start, Backspace is Select, and Escape quits. The window uses tkinter, which some Linux systems package separately as `python3-tk`. Any cartridge file up to 32 KiB can go in place of `snake.gb`.

The CPU also works alone, on any bytes you give it:

```sh
python3 - <<'PYTHON'
from gameboy import CPU

cpu = CPU()
# Load 42 into B, increment B, then halt.
cpu.load_rom(bytes([0x06, 0x2A, 0x04, 0x76]))
cpu.run()
print(f"B={cpu.B}, PC={cpu.PC}")
PYTHON
```

```text
B=43, PC=4
```

The same program from the command line, given as hex:

```sh
python3 -m gameboy run --hex "06 2A 04 76"
python3 -m gameboy disasm --hex "06 2A 04 76"
```

```text
halted, and no interrupt can wake it after 4 cycles
A=00 F=---- BC=2B00 DE=0000 HL=0000 SP=0000 PC=0004

0000  06 2A     LD B, $2A
0002  04        INC B
0003  76        HALT
```

Both commands also take a file of raw bytes. `run --trace` prints each instruction as it goes. `run --rom` starts at `$0100` with the registers a cartridge would see, and works for ROMs up to 32 KiB. `picture` saves the screen as a PNG.

## What works

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/opcodes-dark.svg"><img src="docs/opcodes-light.svg" alt="A 16 by 16 map of the processor's one-byte codes, colored by what they do: load and store, arithmetic and logic, jump and call, rotate, control. Eleven are unused."></picture>

That's every one-byte code, drawn from [the table](gameboy/opcodes.py) the emulator runs on. `$CB` opens a second table of 256 more, which rotate, shift and test bits.

- All 500 instructions, including the 256 behind the `$CB` prefix. The 11 opcodes that don't exist lock the CPU up, as they do on the real chip.
- Interrupts, the one-instruction delay after `EI`, and `HALT` with its bug.
- The memory map, with echo RAM and read-only ROM.
- The timer, cycle by cycle, including its odd behaviour when a register is written mid-count.
- The screen: background, window and sprites, with their interrupts.
- The buttons.
- Serial output. Test programs print through the serial port, and `run` shows what they sent.

## How it is laid out

- `gameboy/opcodes.py` builds the two opcode tables. Most opcodes are a base number plus a register number, so a few loops cover them.
- `gameboy/cpu.py` has the registers, the instructions and interrupts.
- `gameboy/memory.py`, `timer.py`, `screen.py` and `joypad.py` are the rest of the machine.
- `gameboy/window.py` is the window to play in.
- `gameboy/disasm.py` prints instructions, using the same tables as the CPU.

## How the screen works

A picture is 154 lines of 114 cycles. The screen counts down the cycles to its next change of mode, on the same clock as the timer, and draws a whole line when that line's drawing time starts. Real hardware sends out one pixel at a time, so a program that changes the scroll or palette halfway along a line would look different here.

Python is slow at touching single pixels, and there are 1.4 million a second. So the background is handled eight at a time: a tile's row is two bytes, each looked up in a table that spreads its bits into eight bytes, and the two results combine into a row of color numbers. Only sprites go pixel by pixel.

## Where the timing comes from

The obvious way to count cycles is a table: `CALL` takes 6, so run `CALL`, then add 6 to the clock. The total is right, but the timer then sees the whole instruction happen at one instant, and programs can notice. `LDH A, [$05]` reads the timer in its third cycle, so a tick during the first two has to show up in the value.

So I didn't use one. Every byte the CPU reads or writes goes through one of two methods, and each of them moves the timer and serial port on by one cycle before touching memory. A third method covers cycles where the CPU is busy without using memory. `CALL` reads three bytes, is busy for one cycle and writes two bytes, so it takes 6 because of what it does.

It also means the tests can compare each instruction's total with the published cycle table, because those numbers appear nowhere in `gameboy/`. The cost is speed, since every cycle is a few Python calls.

Interrupts need the same care. If the CPU looks for them before it fetches an opcode, every total is still right, but one program with a result measured on real hardware (`rapid_toggle` in the tests) goes round its loop once too often. The check has to come after the fetch, one cycle later.

## Tests

```sh
python3 -m unittest
```

- Every opcode's name, length, cycle count and flag column is checked against a copy of the [gbdev opcode table](https://gbdev.io/gb-opcodes/optables/).
- 8-bit arithmetic, `DAA`, rotates, bit operations and `ADD SP, e8` run on every possible input for the byte operands and flags they use. 16-bit `ADD HL` uses edge cases and random pairs.
- 16 short programs from the [Mooneye Test Suite](https://github.com/Gekkio/mooneye-test-suite) have expected results measured on real Game Boys. They need only the CPU and timer, and are rewritten here from its source.
- A few whole programs are compared with Python's own answers, such as a CRC-32 against `zlib`.

Three test sets written by other people also run on every push. They aren't in this repository, and the top of `tests/test_external.py` says how to run them yourself.

| Test set | Result |
|---|---|
| [SingleStepTests](https://github.com/SingleStepTests/sm83): 1,000 cases for each of the 500 instructions, comparing registers, memory and every read, write and idle cycle | All pass except `STOP` |
| [dmg-acid2](https://github.com/mattcurrie/dmg-acid2): one picture that needs scrolling, the window, and sprite order, flips and limits to be right | All 23,040 pixels match |
| [Blargg's test ROMs](https://github.com/retrio/gb-test-roms): `cpu_instrs` (11), `instr_timing` and `mem_timing` (3) | All 15 pass |

`STOP` is a disagreement about its length. SingleStepTests counts one byte. [Pan Docs](https://gbdev.io/pandocs/Reducing_Power_Consumption.html) says it is normally two with the second ignored, and I followed that. The test allows for that one byte and still checks the rest of the case, apart from how long `STOP` lasts.

Blargg's sound and sprite memory tests need hardware that isn't here, and the versions over 32 KiB need bank switching, so I didn't run those.

`python3 -m tests.benchmark` measures the CPU alone, which ran at 2.8 times the speed of a Game Boy on an Apple M4 with Python 3.14. Snake, with the screen drawing, ran at about 3 times, since the CPU spends most of a frame asleep.

## What's missing

- Sound. Its registers read as `$FF` and ignore writes.
- Changes in the middle of a line, as above. The time a line takes to draw is fixed, though sprites make it vary on real hardware. Video memory can be reached at any time, when a real Game Boy would block it, and the copy into sprite memory is instant.
- Cartridge bank switching, so nothing over 32 KiB. `$A000` to `$BFFF` is always plain RAM.
- The boot ROM and Game Boy Color features.
- `STOP` is simplified. Everything freezes until the program sees a button press.
- `snake.gb` has no cartridge header, so it runs here but a real Game Boy would refuse it.
- A serial transfer starts its clock when the program asks. On real hardware it lines up with a clock that is already running, so the end can be off by part of a bit.

[MIT](LICENSE)
