; WS2801 3-channel constant-current LED driver chain, clocked serial data (CKI + SDI).
;
; Instructions : 17 (of 256)
; Engines/pins : 1 engine. CKI = P0 (side-set, clock), SDI = P1 (OUT PINS).
; Protocol     : per LED one 24-bit frame, R7..R0 then G7..G0 then B7..B0, MSB first. Data is
;                read into the shift registers on each CKI rising edge. The frames of all LEDs
;                are sent back to back; the first frame goes to the LED nearest the controller
;                (the chip relays bits after its 24th rising edge). After the last frame CKI is
;                held low for LATCH_TICKS ticks (600 us), which latches the data in every chip.
;                Any CKI low period longer than 500 us latches and resets the chip, so no gap
;                longer than that may occur inside a frame sequence.
; Host         : word 0 = LED count (1..n); then one word per LED: red << 16 | green << 8 | blue
;                (bits 31..24 are ignored).
; Timing       : tick = 100 ns (div 6). CKI period 200 ns (5 MHz, half period 100 ns), below the
;                25 MHz input limit. Latch: CKI low 600 us (> 500 us). Data bits change while CKI
;                is low and are sampled on the rising edge (WS2801 Preliminary V0.3, Nov 2008,
;                section "Gray Scale Data Word Format and Timing", page 11, and Fig 10, page 12).
;                The datasheet extract gives no setup or hold figures; none are claimed here.
; Oracle       : sigrok-cli spi (CKI as clock, SDI as MOSI, mode 0) chained to rgb_led_spi, which
;                groups three bytes as R, G, B. Plus a self-written WS2801 chain model in the test
;                (sampling on CKI rising edges, latch after 500 us CKI low). Spec: WS2801 datasheet.
.define LATCH_TICKS 6000             ; 600 us at 100 ns per tick
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=1 set_count=1
    out_shift_right=0
    div=6
}
.macro bits n                       ; send n bits from OSR, MSB first; CKI low while data changes
    set x, \n - 1 side 0
\@b:
    out pins, 1 side 0
    jmp x-- \@b side 1
.endm
    mov pindirs, ~null side 0
    mov pins, null side 0
.wrap_target
    pull block side 0
    mov y, osr
    sub y, 1                        ; y = LED count - 1
led:
    pull block side 0               ; one word per LED: R << 16 | G << 8 | B
    out null, 8 side 0              ; drop the unused top 8 bits
    bits 24
    jmp y-- led side 0
    setr tmr, LATCH_TICKS side 0    ; CKI low for the latch time
latch:
    jmp tmr_z done side 0
    jmp latch side 0
done:
    mov y, y side 0
.wrap
