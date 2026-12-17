; SEGA Maple bus transmitter (host side of a Dreamcast controller port): two-wire bit-pair signalling.
;
; Instructions : 61 (of 256)
; Engines/pins : 1 engine. SDCKA = P14 (uo_out[4]), SDCKB = P15 (uo_out[5]), both driven (the open-collector pull-ups are outside the chip).
; Protocol     : idle both lines high. Start pattern: A low, B pulsed low 4 times, then A high with B high. Data is sent in
;                bit pairs, MSB first: the first bit of a pair is the level of B at the falling edge of A, the second bit the level
;                of A at the falling edge of B (each line is the clock of the other). End pattern: A falls, rises, falls again with B
;                low, then B and A both rise. A frame is size, source, destination, command, 4 x size data bytes, and an XOR
;                checksum of all the earlier bytes (the host builds that).
; Host         : one word with the frame length in bytes (checksum included), then one word per byte with the byte in bits 31:24.
; Timing       : tick = 7 clks = 116.7 ns at 60 MHz; every bit pair takes 9 ticks (1.05 us), so the rate is 1.9 Mbit/s against the
;                2 Mbit/s of the Maple bus. The path through the pair has the same length for a 0 and a 1.
; Oracle       : sigrok-cli maple_bus (size, source, destination, command, data, checksum annotations and its checksum and size errors).
.define DIV 7

.config {
    out_base=15 out_count=1
    set_base=14 set_count=1
    div=DIV
    out_shift_right=0
}
    set pins, 1
    set pindirs, 1
    mov pins, ~null                 ; B high
    mov pindirs, ~null
.wrap_target
    pull block
    mov y, osr                      ; frame length in bytes
    sub y, 1
    set pins, 0                     ; start pattern: A low with B high
    set x, 3
spat:
    mov pins, null                  ; B pulses low four times
    mov pins, ~null
    jmp x-- spat
    set pins, 1                     ; A rises with B high
    mov pins, null                  ; the initial B fall with A high
byte:
    pull block
    out pins, 1                     ; pair 0: B = first bit
    set pins, 0                     ; A falls: the first bit is on B
    mov pins, ~null                 ; B high so that it can fall as a clock
    out x, 1
    jmp !x z0
    set pins, 1                     ; second bit 1: A high
    jmp j0
z0:
    nop [1]
j0:
    mov pins, null                  ; B falls: the second bit is on A
    set pins, 1                     ; A high again for the next A fall
    out pins, 1                     ; pair 1: B = first bit
    set pins, 0                     ; A falls: the first bit is on B
    mov pins, ~null                 ; B high so that it can fall as a clock
    out x, 1
    jmp !x z1
    set pins, 1                     ; second bit 1: A high
    jmp j1
z1:
    nop [1]
j1:
    mov pins, null                  ; B falls: the second bit is on A
    set pins, 1                     ; A high again for the next A fall
    out pins, 1                     ; pair 2: B = first bit
    set pins, 0                     ; A falls: the first bit is on B
    mov pins, ~null                 ; B high so that it can fall as a clock
    out x, 1
    jmp !x z2
    set pins, 1                     ; second bit 1: A high
    jmp j2
z2:
    nop [1]
j2:
    mov pins, null                  ; B falls: the second bit is on A
    set pins, 1                     ; A high again for the next A fall
    out pins, 1                     ; pair 3: B = first bit
    set pins, 0                     ; A falls: the first bit is on B
    mov pins, ~null                 ; B high so that it can fall as a clock
    out x, 1
    jmp !x z3
    set pins, 1                     ; second bit 1: A high
    jmp j3
z3:
    nop [1]
j3:
    mov pins, null                  ; B falls: the second bit is on A
    set pins, 1                     ; A high again for the next A fall
    jmp y-- byte
    set pins, 0                     ; end pattern: A falls, rises, falls again with B low
    set pins, 1
    set pins, 0
    mov pins, ~null                 ; B rises, then A: both high ends the frame
    set pins, 1
.wrap
