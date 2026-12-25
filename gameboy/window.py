"""A window to play in, using tkinter, which comes with most Python installs."""

import time
import tkinter

from .screen import FRAME_CYCLES, HEIGHT, WIDTH

FRAME_SECONDS = FRAME_CYCLES / 1_048_576
GRAYS = bytes((255, 170, 85, 0)).ljust(256, b"\0")
KEYS = {
    "Right": "right", "Left": "left", "Up": "up", "Down": "down",
    "x": "a", "z": "b", "Return": "start", "BackSpace": "select",
}


def play(cpu, scale=3):
    window = tkinter.Tk()
    window.title("Game Boy")
    window.resizable(False, False)
    label = tkinter.Label(window, borderwidth=0)
    label.pack()
    next_frame = time.perf_counter()

    def show():
        nonlocal next_frame
        cpu.run_frame()
        picture = b"P5 %d %d 255 " % (WIDTH, HEIGHT) + cpu.memory.screen.pixels.translate(GRAYS)
        label.image = tkinter.PhotoImage(data=picture, format="ppm").zoom(scale)
        label.configure(image=label.image)
        # After falling behind, carry on from now instead of racing to catch up.
        next_frame = max(next_frame + FRAME_SECONDS, time.perf_counter() - FRAME_SECONDS)
        window.after(max(1, round((next_frame - time.perf_counter()) * 1000)), show)

    for key, button in KEYS.items():
        window.bind(f"<KeyPress-{key}>", lambda event, button=button: cpu.press(button))
        window.bind(f"<KeyRelease-{key}>", lambda event, button=button: cpu.release(button))
    window.bind("<Escape>", lambda event: window.destroy())
    show()
    window.mainloop()
