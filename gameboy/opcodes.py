"""The SM83 instruction set as two 256-entry tables.

Opcodes are regular: most of them are a base value plus a register, pair or
condition number in fixed bits. The loops below follow that layout, so each
line describes a whole family of instructions. The CPU looks up `method` and
`args`; the disassembler uses only `text`.

Operands in `text` are placeholders: n8/n16 are values, a8/a16 are addresses
and e8 is a signed offset. Spelling follows https://gbdev.io/gb-opcodes/.
"""

from typing import NamedTuple

R8 = ("B", "C", "D", "E", "H", "L", "[HL]", "A")
R16 = ("BC", "DE", "HL", "SP")
R16_STACK = ("BC", "DE", "HL", "AF")
R16_MEMORY = ("BC", "DE", "HL+", "HL-")
CONDITIONS = ("NZ", "Z", "NC", "C")
ALU = ("ADD", "ADC", "SUB", "SBC", "AND", "XOR", "OR", "CP")
ROTATE = ("RLC", "RRC", "RL", "RR", "SLA", "SRA", "SWAP", "SRL")


class Op(NamedTuple):
    text: str
    method: str
    args: tuple[int, ...] = ()


ILLEGAL = Op("ILLEGAL", "illegal")


def _build_main():
    table = [ILLEGAL] * 256

    for i in range(4):
        row = i << 4
        table[0x01 | row] = Op(f"LD {R16[i]}, n16", "ld_r16_n16", (i,))
        table[0x02 | row] = Op(f"LD [{R16_MEMORY[i]}], A", "ld_mem_a", (i,))
        table[0x03 | row] = Op(f"INC {R16[i]}", "inc_r16", (i,))
        table[0x09 | row] = Op(f"ADD HL, {R16[i]}", "add_hl_r16", (i,))
        table[0x0A | row] = Op(f"LD A, [{R16_MEMORY[i]}]", "ld_a_mem", (i,))
        table[0x0B | row] = Op(f"DEC {R16[i]}", "dec_r16", (i,))
        table[0xC1 | row] = Op(f"POP {R16_STACK[i]}", "pop", (i,))
        table[0xC5 | row] = Op(f"PUSH {R16_STACK[i]}", "push", (i,))

        condition = i << 3
        table[0x20 | condition] = Op(f"JR {CONDITIONS[i]}, e8", "jr_if", (i,))
        table[0xC0 | condition] = Op(f"RET {CONDITIONS[i]}", "ret_if", (i,))
        table[0xC2 | condition] = Op(f"JP {CONDITIONS[i]}, a16", "jp_if", (i,))
        table[0xC4 | condition] = Op(f"CALL {CONDITIONS[i]}, a16", "call_if", (i,))

    for i in range(8):
        middle = i << 3
        table[0x04 | middle] = Op(f"INC {R8[i]}", "inc_r8", (i,))
        table[0x05 | middle] = Op(f"DEC {R8[i]}", "dec_r8", (i,))
        table[0x06 | middle] = Op(f"LD {R8[i]}, n8", "ld_r8_n8", (i,))
        table[0xC6 | middle] = Op(f"{ALU[i]} A, n8", "alu_n8", (i,))
        table[0xC7 | middle] = Op(f"RST ${middle:02X}", "rst", (middle,))
        for j in range(8):
            table[0x40 | middle | j] = Op(f"LD {R8[i]}, {R8[j]}", "ld_r8_r8", (i, j))
            table[0x80 | middle | j] = Op(f"{ALU[i]} A, {R8[j]}", "alu_r8", (i, j))

    # What is left has no pattern worth a loop. HALT sits where LD [HL], [HL]
    # would be, so it has to come after the loop above.
    table[0x00] = Op("NOP", "nop")
    table[0x07] = Op("RLCA", "rotate_a", (0,))
    table[0x08] = Op("LD [a16], SP", "ld_a16_sp")
    table[0x0F] = Op("RRCA", "rotate_a", (1,))
    table[0x10] = Op("STOP n8", "stop")
    table[0x17] = Op("RLA", "rotate_a", (2,))
    table[0x18] = Op("JR e8", "jr")
    table[0x1F] = Op("RRA", "rotate_a", (3,))
    table[0x27] = Op("DAA", "daa")
    table[0x2F] = Op("CPL", "cpl")
    table[0x37] = Op("SCF", "scf")
    table[0x3F] = Op("CCF", "ccf")
    table[0x76] = Op("HALT", "halt")
    table[0xC3] = Op("JP a16", "jp")
    table[0xC9] = Op("RET", "ret")
    table[0xCB] = Op("PREFIX", "prefix")
    table[0xCD] = Op("CALL a16", "call")
    table[0xD9] = Op("RETI", "reti")
    table[0xE0] = Op("LDH [a8], A", "ldh_a8_a")
    table[0xE2] = Op("LDH [C], A", "ldh_c_a")
    table[0xE8] = Op("ADD SP, e8", "add_sp_e8")
    table[0xE9] = Op("JP HL", "jp_hl")
    table[0xEA] = Op("LD [a16], A", "ld_a16_a")
    table[0xF0] = Op("LDH A, [a8]", "ldh_a_a8")
    table[0xF2] = Op("LDH A, [C]", "ldh_a_c")
    table[0xF3] = Op("DI", "di")
    table[0xF8] = Op("LD HL, SP+e8", "ld_hl_sp_e8")
    table[0xF9] = Op("LD SP, HL", "ld_sp_hl")
    table[0xFA] = Op("LD A, [a16]", "ld_a_a16")
    table[0xFB] = Op("EI", "ei")
    return tuple(table)


def _build_prefixed():
    """Opcodes after a $CB byte: two bits of group, three of bit, three of register."""
    table = []
    for opcode in range(256):
        group, i, j = opcode >> 6, opcode >> 3 & 7, opcode & 7
        if group == 0:
            table.append(Op(f"{ROTATE[i]} {R8[j]}", "rotate_r8", (i, j)))
        elif group == 1:
            table.append(Op(f"BIT {i}, {R8[j]}", "bit", (i, j)))
        elif group == 2:
            table.append(Op(f"RES {i}, {R8[j]}", "res", (i, j)))
        else:
            table.append(Op(f"SET {i}, {R8[j]}", "set", (i, j)))
    return tuple(table)


MAIN = _build_main()
PREFIXED = _build_prefixed()
