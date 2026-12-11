; MAX7219 8-digit display driver: initialises the chip, then writes digit registers.
;
; Instructions : 50 (of 256)
; Engines/pins : 1 engine. CLK = P0 (side-set), DIN = P1 (OUT PINS), LOAD/CS = P2 (SET).
; Protocol     : 16-bit frames MSB first, data shifted on CLK rising edges, LOAD high
;                at the end of the frame latches it. Init: shutdown off (0x0C01), decode
;                mode none (0x0900), scan limit 8 digits (0x0B07), intensity 8
;                (0x0A08), display test off (0x0F00). Then one frame per host word.
; Host         : TX word = register << 8 | data (digit registers 1-8, or any register).
; Timing       : CLK = 2.5 MHz (tick = 100 ns = 6 clks, two ticks per bit, max 10 MHz in
;                the datasheet); LOAD low 0.6 us before the first clock and high 0.6 us.
; Oracle       : sigrok-cli spi + max7219 decoder (register and digit annotations).
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=2 set_count=1
    out_shift_right=0
    div=6
}
.macro frame                        ; send the 16 bits in OSR[31:16] with LOAD low
    set pins, 0 side 0 [5]
    set x, 15 side 0
\@b:
    out pins, 1 side 0
    jmp x-- \@b side 1
    set pins, 1 side 0 [5]          ; LOAD high latches
.endm
.macro reg val                      ; constant register write
    set y, \val
    mov osr, y
    out null, 16                    ; move the 16 constant bits to the top
    frame
.endm
    set pins, 1 side 0
    set pindirs, 1 side 0           ; LOAD
    mov pindirs, ~null side 0       ; DIN
    reg 0x0C01
    reg 0x0900
    reg 0x0B07
    reg 0x0A08
    reg 0x0F00
.wrap_target
    pull block side 0
    out null, 16
    frame
.wrap
