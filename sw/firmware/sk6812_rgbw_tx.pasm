; SK6812 RGBW LED strip transmitter, 800 kHz, 32-bit GRBW from the TX FIFO.
;
; Instructions : 4 (of 256)
; Engines/pins : 1 engine. DIN = PIN (default P14) via side-set.
; Protocol     : one wire, bit period 1.25 us; a 0 is high 0.3 us (here 375 ns), a 1 is
;                high 0.6 us (here 750 ns); reset = low for >= 80 us (the FIFO stays empty).
;                32 bits per LED in the order G, R, B, W, MSB first.
; Host         : one TX word per LED = G << 24 | R << 16 | B << 8 | W.
; Timing       : div = 7.5 clks per tick, 10 ticks per bit (75 clks). T0H 375 ns,
;                T1H 750 ns, +-150 ns spec. Autopull at 32 bits.
; Oracle       : self-oracle: pulse-width decoder of the wire (sigrok rgb_led_ws281x only
;                decodes 24-bit pixels, it has no RGBW mode). Spec: SK6812 RGBW datasheet.
.define PIN 14
.side_set 1

.config {
    side_base=PIN
    out_shift_right=0
    autopull=1 pull_thresh=32
    div=7.5
}
.wrap_target
bitloop:
    out x, 1        side 0 [3]
    jmp !x do_zero  side 1 [2]
do_one:
    jmp bitloop     side 1 [2]
do_zero:
    nop             side 0 [2]
.wrap
