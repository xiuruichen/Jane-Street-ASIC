; SK6812 RGBW LED strip transmitter, 800 kHz, 32-bit GRBW from the TX FIFO.
;
; Instructions : 4 (of 256)
; Engines/pins : 1 engine. DIN = PIN (default P14) via side-set.
; Protocol     : one wire, bit period 1.2 us; datasheet nominals T0H 0.3 us, T0L 0.9 us,
;                T1H 0.6 us, T1L 0.6 us, each +-0.15 us; reset = low for >= 80 us (the FIFO
;                stays empty).
;                32 bits per LED in the order G, R, B, W, MSB first.
; Host         : one TX word per LED = G << 24 | R << 16 | B << 8 | W.
; Timing       : div = 9 clks per tick (150 ns), 8 ticks per bit (72 clks = 1.2 us):
;                T0H 2 ticks (300 ns), T0L 6 (900 ns), T1H 4 (600 ns), T1L 4 (600 ns),
;                exactly the nominals. Autopull at 32 bits.
; Oracle       : self-oracle: pulse-width decoder of the wire (sigrok rgb_led_ws281x only
;                decodes 24-bit pixels, it has no RGBW mode). Spec: SK6812 RGBW datasheet.
.define PIN 14
.side_set 1

.config {
    side_base=PIN
    out_shift_right=0
    autopull=1 pull_thresh=32
    div=9
}
.wrap_target
bitloop:
    out x, 1        side 0 [3]
    jmp !x do_zero  side 1 [1]
do_one:
    jmp bitloop     side 1 [1]
do_zero:
    nop             side 0 [1]
.wrap
