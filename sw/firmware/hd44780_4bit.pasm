; HD44780 character LCD driver, 4-bit bus, write only.
;
; Instructions : 102 (of 256)
; Engines/pins : 1 engine. D4..D7 = P0..P3 (OUT PINS, 4 bits), E = P4 (side-set),
;                RS = P5 (SET PINS). R/W is tied low outside the chip.
; Protocol     : power-on init by instruction (HD44780U datasheet, figure 24): wait, then
;                0x3, wait, 0x3, wait, 0x3, 0x2 (switch to 4-bit), then function set 0x28
;                (2 lines, 5x8), display off 0x08, clear 0x01, entry mode 0x06, display on
;                0x0C. Afterwards each host word is one command or character byte, sent as
;                high nibble then low nibble, each latched by an E pulse.
; Host         : one TX word per byte = RS << 31 | byte << 23 (RS 1 = character data).
; Timing       : tick = TICK clks (default 600 = 10 us at 60 MHz). E high 2 ticks (min
;                230 ns); after every byte a fixed wait of 6 x 33 ticks = 1.98 ms, which is
;                longer than the slowest instruction (clear and return home,
;                1.52 ms: HD44780U Table 6 at fosc 270 kHz), so any byte is safe.
;                Power-on wait 42.2 ms, then 4.3 ms and 120 us (E fall to the next E rise) between
;                the three 0x3 writes, then 0.66 ms before the 0x2 and before the first byte.
; Oracle       : sigrok-cli parallel bus capture (E as clock, D4..D7 and RS) plus a
;                self-written HD44780 nibble/byte check in the test: self-oracle for the
;                command semantics (sigrok has no HD44780 decoder). Spec: Hitachi HD44780U datasheet.
.define TICK 600
.side_set 1
.config {
    side_base=4
    out_base=0 out_count=4
    set_base=5 set_count=1
    out_shift_right=0
    div=TICK
}
.macro pause n                       ; about 33 * n ticks
    set y, \n - 1 side 0
\@w:
    nop side 0 [31]
    jmp y-- \@w side 0
.endm
.macro enib v                       ; constant nibble with an E pulse
    set x, \v side 0
    mov pins, x side 0
    nop side 1 [1]
    nop side 0 [1]
.endm
.macro ebyte v                      ; constant command byte, RS low
    enib (\v >> 4)
    enib (\v & 15)
    pause 6
.endm
    set pindirs, 1 side 0
    mov pindirs, ~null side 0
    set pins, 0 side 0
    pause 128                       ; 42 ms power-on wait
    enib 3
    pause 13                        ; 4.3 ms
    enib 3
    nop side 0 [6]                  ; 7 ticks: 120 us from E fall to the next E rise
    enib 3
    pause 2
    enib 2
    pause 2
    ebyte 0x28
    ebyte 0x08
    ebyte 0x01
    ebyte 0x06
    ebyte 0x0C
.wrap_target
    pull block side 0
    out x, 1 side 0                 ; RS
    jmp !x cmd side 0
    set pins, 1 side 0
    jmp go side 0
cmd:
    set pins, 0 side 0
go:
    out pins, 4 side 0
    nop side 1 [1]
    nop side 0 [1]
    out pins, 4 side 0
    nop side 1 [1]
    nop side 0 [1]
    pause 6
.wrap
