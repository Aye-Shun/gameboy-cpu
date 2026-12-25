"""Assembles snake.asm into snake.gb. Run with: python3 -m examples.build"""

from pathlib import Path

from tests.helpers import assemble

HERE = Path(__file__).parent


def build():
    return assemble((HERE / "snake.asm").read_text())


if __name__ == "__main__":
    size = (HERE / "snake.gb").write_bytes(build())
    print(f"snake.gb: {size} bytes")
