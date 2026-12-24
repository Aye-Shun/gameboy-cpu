"""Turn machine code back into text, using the same tables the CPU runs from."""

from .opcodes import ILLEGAL, MAIN, PREFIXED


def decode(read, address):
    """Decode one instruction. `read(address)` returns a byte. Returns (length, text)."""
    opcode = read(address)
    if opcode == 0xCB:
        return 2, PREFIXED[read((address + 1) & 0xFFFF)].text
    op = MAIN[opcode]
    if op is ILLEGAL:
        return 1, f"DB ${opcode:02X}"

    if "16" in op.text:
        value = read((address + 1) & 0xFFFF) | read((address + 2) & 0xFFFF) << 8
        return 3, op.text.replace("n16", f"${value:04X}").replace("a16", f"${value:04X}")
    if "8" in op.text and op.method != "rst":
        value = read((address + 1) & 0xFFFF)
        signed = value - 256 if value > 127 else value
        if op.method in ("jr", "jr_if"):  # show where it goes
            text = op.text.replace("e8", f"${(address + 2 + signed) & 0xFFFF:04X}")
        elif "+e8" in op.text:
            text = op.text.replace("+e8", f"{signed:+d}")
        else:
            text = (
                op.text.replace("n8", f"${value:02X}")
                .replace("a8", f"$FF{value:02X}")
                .replace("e8", str(signed))
            )
        return 2, text
    return 1, op.text


def disassemble(data, start=0):
    """Yield (address, bytes, text) from the first byte on, assuming it is all code."""
    offset = 0
    while offset < len(data):
        try:
            length, text = decode(lambda address: data[address - start], start + offset)
        except IndexError:  # the last instruction is cut off
            length, text = 1, f"DB ${data[offset]:02X}"
        yield start + offset, data[offset:offset + length], text
        offset += length
