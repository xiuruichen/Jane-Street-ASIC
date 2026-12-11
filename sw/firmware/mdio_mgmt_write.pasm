; MDIO (IEEE 802.3 clause 22) management write frames.
;
; Instructions : 16 (of 256)
; Engines/pins : 1 engine. MDC = P0 (side-set), MDIO = P1 (OUT PINS, driven; the bus is
;                released high between frames by an external pull-up).
; Protocol     : 32 preamble ones, then ST=01, OP=01 (write), PHYAD (5), REGAD (5),
;                TA=10, DATA (16), MSB first; MDIO changes while MDC is low and is
;                sampled on the rising edge.
; Host         : one TX word per frame = the 32 bits after the preamble
;                (0x5 << 28 | phy << 23 | reg << 18 | 2 << 16 | data).
; Timing       : MDC = 2.5 MHz (tick = 200 ns = 12 clks, two ticks per bit); idle gap of 8 MDC
;                clocks between frames.
; Oracle       : sigrok-cli mdio decoder (PHY, register, data). Spec: IEEE 802.3 cl. 22.
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    out_shift_right=0
    div=12
}
.macro bits n
    set x, \n - 1 side 0
\@b:
    out pins, 1 side 0
    jmp x-- \@b side 1
.endm
    mov pindirs, ~null side 0
.wrap_target
    pull block side 0
    mov isr, osr
    mov osr, ~null
    bits 32                         ; preamble
    mov osr, isr
    bits 32
    mov osr, ~null
    bits 8                          ; idle, MDIO high
    nop side 0
.wrap
