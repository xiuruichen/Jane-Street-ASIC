; T55xx / EM4305 style 125 kHz RFID reader write: field-gap (OOK) encoding of a write command.
;
; Instructions : 16 (of 256)
; Engines/pins : 1 engine. Field enable = P14 (uo_out[4]), high = RF field on, low = field off (gap). The 125 kHz carrier is generated outside the chip.
; Protocol     : the reader switches its field off for short gaps and the tag reads the time between gaps. A command is a start gap
;                (field off 30 field clocks of 8 us), then for each bit the field is on for 24 field clocks (0) or 56 field clocks (1)
;                and then a write gap of 14 field clocks. After the last gap the field stays on for 96 field clocks (the tag leaves
;                write mode after 64). The host builds the command bits: opcode 10 or 11 (2 bits), an optional 32 bit password, the
;                lock bit, 32 data bits, and the 3 bit block address (38 or 70 bits).
; Host         : one word per command bit: bit 31 = the bit, bit 30 = 1 on the last bit of the command.
; Timing       : tick = 1 field clock = 8 us = 480 clks at 60 MHz (div 480). The bit loop has the same length for both gaps and the
;                instructions inside the on time are counted in it: on time 24 or 56 ticks, gap 14 ticks.
; Oracle       : sigrok-cli t55xx (opcode, password, lock, data and address annotations) and an exact check of every on time and gap width.
.define DIV 480

.config {
    out_base=14 out_count=1
    set_base=14 set_count=1
    div=DIV
    out_shift_right=0
    autopull=1 pull_thresh=2
}
    set pins, 1
    set pindirs, 1
    set pins, 1 [31]                ; the field is on before the first command
    set pins, 1 [31]
.wrap_target
    set pins, 0 [29]                ; start gap: 30 field clocks off
bit:
    set pins, 1                     ; the field comes on: the on time starts here
    out x, 1                        ; the bit (the word is fetched by autopull)
    out y, 1                        ; 1 on the last bit of the command
    jmp !x zero
    nop [31]                        ; a 1: 32 more ticks
zero:
    nop [19]
    set pins, 0 [12]                ; write gap: 13 ticks here and 1 for the jump below
    jmp !y bit
    set pins, 1 [31]                ; the field stays on after the command: 96 field clocks
    set pins, 1 [31]
    set pins, 1 [31]
.wrap
