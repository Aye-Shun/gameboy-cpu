# Snake. The 20 by 18 tiles on the screen are the whole game board: to find out
# what the snake is about to hit, the program reads the tile that is there.
#
# Tiles:    0 empty, 1 wall, 2 body, 3 food, 4 head
# $C100+i   low byte of the address of body part i's tile
# $C200+i   high byte. i counts up and wraps at 256, so a move adds one part at
#           the head end and drops one at the tail end. Nothing gets shifted.
# $FF80     i of the head
# $FF81     i of the tail
# $FF82     next step: what to add to the head's address (1, -1, 32 or -32)
# $FF83     the step taken last
# $FF84     frames until the next move
# $FF85     random number

.org $40                    # vertical blank: only has to wake HALT up
RETI

.org $100
JP start

.org $150
start:
DI
LD SP, $FFFE
wait_for_blank:             # the screen may only be switched off here
LDH A, [$44]
CP A, 144
JR NZ, wait_for_blank
XOR A, A
LDH [$40], A

LD HL, tiles
LD DE, $8000
LD C, 80
copy_tiles:
LD A, [HL+]
LD [DE], A
INC E
DEC C
JR NZ, copy_tiles

LD HL, $9800
clear_map:
XOR A, A
LD [HL+], A
LD A, H
CP A, $9C
JR NZ, clear_map

LD HL, $9800
LD DE, $9A20
LD C, 20
LD A, 1
top_and_bottom:
LD [HL+], A
LD [DE], A
INC E
DEC C
JR NZ, top_and_bottom

LD HL, $9800
LD C, 18
left_and_right:
LD [HL], 1
LD DE, 19
ADD HL, DE
LD [HL], 1
LD DE, 13
ADD HL, DE
DEC C
JR NZ, left_and_right

LD HL, $9923                # three parts, heading right
LD E, 0
place_snake:
LD [HL], 2
CALL store_part
INC HL
INC E
LD A, E
CP A, 3
JR NZ, place_snake
DEC HL
LD [HL], 4
LD A, 2
LDH [$80], A
XOR A, A
LDH [$81], A
LDH [$42], A
LDH [$43], A
INC A
LDH [$82], A
LDH [$83], A
LD A, 8
LDH [$84], A
CALL place_food

LD A, $E4
LDH [$47], A
LD A, $91
LDH [$40], A
XOR A, A
LDH [$0F], A
INC A
LDH [$FF], A
EI

each_frame:
HALT
CALL read_buttons
LDH A, [$84]
DEC A
LDH [$84], A
JR NZ, each_frame
LD A, 8
LDH [$84], A
CALL move
JR each_frame

read_buttons:
LD A, $20
LDH [$00], A
LDH A, [$00]
LD B, 1
BIT 0, A
JR Z, turn
LD B, -1
BIT 1, A
JR Z, turn
LD B, -32
BIT 2, A
JR Z, turn
LD B, 32
BIT 3, A
JR Z, turn
RET
turn:                       # straight back is not allowed: the two add up to 0
LDH A, [$83]
ADD A, B
RET Z
LD A, B
LDH [$82], A
RET

move:
LDH A, [$80]
LD E, A
CALL load_part
LD [HL], 2
LDH A, [$82]
LDH [$83], A
LD C, A                     # make the step 16 bits wide, keeping its sign
RLA
SBC A, A
LD B, A
ADD HL, BC
LD A, [HL]
CP A, 3
JR Z, eat
OR A, A
JR NZ, crash
CALL add_head
LDH A, [$81]
LD E, A
INC A
LDH [$81], A
CALL load_part
LD [HL], 0
RET

eat:
CALL add_head
JR place_food

add_head:
LD [HL], 4
LDH A, [$80]
INC A
LDH [$80], A
LD E, A
store_part:                 # HL to part E
LD D, $C1
LD A, L
LD [DE], A
INC D
LD A, H
LD [DE], A
RET

load_part:                  # part E to HL
LD D, $C1
LD A, [DE]
LD L, A
INC D
LD A, [DE]
LD H, A
RET

crash:
LD C, 60
stay:
HALT
DEC C
JR NZ, stay
JP start

place_food:                 # keep guessing until a guess is an empty tile
LDH A, [$85]
LD B, A
ADD A, A
ADD A, A
ADD A, B
INC A
LDH [$85], A
LD B, A
LDH A, [$04]
ADD A, B
LD L, A
AND A, 31
CP A, 19
JR NC, place_food
LDH A, [$85]
SWAP A
AND A, 3
CP A, 3
JR Z, place_food
ADD A, $98
LD H, A
CP A, $9A
JR NZ, on_the_board
LD A, L
CP A, $20
JR NC, place_food
on_the_board:
LD A, [HL]
OR A, A
JR NZ, place_food
LD [HL], 3
RET

tiles:                      # two bytes a row: low bits, then high bits
.db $00,$00, $00,$00, $00,$00, $00,$00, $00,$00, $00,$00, $00,$00, $00,$00
.db $FF,$FF, $80,$F7, $80,$F7, $FF,$FF, $FF,$FF, $08,$7F, $08,$7F, $FF,$FF
.db $7E,$7E, $81,$FF, $81,$FF, $81,$FF, $81,$FF, $81,$FF, $81,$FF, $7E,$7E
.db $0C,$0C, $10,$10, $7E,$7E, $DF,$FF, $BF,$FF, $FF,$FF, $7E,$7E, $3C,$3C
.db $7E,$7E, $FF,$FF, $DB,$DB, $DB,$DB, $FF,$FF, $FF,$FF, $FF,$FF, $7E,$7E
