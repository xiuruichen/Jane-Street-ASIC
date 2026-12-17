; T55xx / EM4305 style 125 kHz RFID reader write: the engine generates the 125 kHz carrier and the write gaps.
;
; Instructions : 26 (of 256)
; Engines/pins : 1 engine. Coil driver = P14 (uo_out[4]): a 125 kHz square carrier while the field is on, held low during a gap.
; Protocol     : a command is a start gap (field off, 30 field clocks of 8 us), then for each bit the carrier runs for 24 cycles (a 0)
;                or 56 cycles (a 1) and the field goes off for a write gap of 24 field clocks; after the last gap the carrier runs for
;                96 cycles (the tag leaves write mode after 64). The host builds the command bits: opcode 10 or 11 (2 bits), an
;                optional 32 bit password, the lock bit, 32 data bits and the 3 bit block address (38 or 70 bits).
; Host         : one word per command bit, bits 31:30 = 00 for a 0, 01 for a 1 and 11 to end the command.
; Timing       : tick = 1/3 field clock = 2.667 us = 160 clks at 60 MHz (div 160); a carrier cycle is three ticks (one high, two low)
;                = 8 us = 125 kHz exactly. Both paths into the next bit take the same number of ticks, so every write gap is
;                72 ticks (24 field clocks).
; Oracle       : sigrok-cli t55xx on the raw coil waveform (opcode, password, lock, data and address annotations) and an exact count of
;                carrier cycles and gap widths on the trace.
.define DIV 160

.config {
    out_base=14 out_count=1
    set_base=14 set_count=1
    div=DIV
    out_shift_right=0
    autopull=1 pull_thresh=2
}
    set pins, 0
    set pindirs, 1
.wrap_target
    set pins, 0 [31]                ; start gap: 30 field clocks = 90 ticks
    set pins, 0 [31]
    set pins, 0 [25]
nxt:
    out x, 2                        ; 0 = bit 0, 1 = bit 1, 3 = end of the command
    jmp !x zero
    sub x, 1
    jmp !x one
    jmp fin
one:
    set y, 30
    add y, 25                       ; 55: the loop below runs 56 cycles
    jmp loop
zero:
    set y, 23                       ; 24 cycles
    nop [3]                         ; the same 7 ticks as the path for a 1
loop:
    set pins, 1                     ; one carrier cycle: 1 tick high, 2 ticks low
    set pins, 0
    jmp y-- loop
    set pins, 0 [31]                ; write gap, field off
    set pins, 0 [29]
    jmp nxt
fin:
    set y, 31
    add y, 64                       ; 95: 96 carrier cycles after the command
c1:
    set pins, 1
    set pins, 0
    jmp y-- c1
.wrap
