; WS2811 LED driver transmitter, 400 kHz (low-speed mode), 24-bit RGB/GRB from the TX FIFO.
;
; Instructions : 4 (of 256)
; Engines/pins : 1 engine. DIN = P14 via side-set.
; Protocol     : one wire, bit period 2.5 us: a 0 is high T0H then low T0L, a 1 is high T1H then
;                low T1L; the data line low for more than 50 us latches the frame (reset).
; Host         : one TX word per pixel = the 24 colour bits in OSR[31:8] (autopull at 24, MSB
;                first), so the host pushes word << 8; the colour order is the one wired to the
;                chip (usually RGB for WS2811, GRB for WS2812).
; Timing       : tick = 100 ns (6 clks): T0H 5 ticks = 500 ns, T0L 20 = 2000 ns (the data sheet
;                nominals), T1H 13 = 1300 ns, T1L 12 = 1200 ns (nominal 1200/1300, tolerance +-150 ns;
;                shifted by 100 ns so that the duty of a 1 is 52 %: the sigrok decoder calls
;                a bit 1 only above 50 %). Bit period 25 ticks = 2.5 us. An empty FIFO holds the line low, which is the
;                latch gap (the host leaves more than 50 us between frames).
; Oracle       : sigrok-cli rgb_led_ws281x on the pin trace (its timing windows are checked
;                in the test) and the pulse-width decoder of refdec (WS2811 limits asserted).
; Spec         : Worldsemi WS2811 data sheet, low-speed mode data transfer time.
.define PIN 14
.side_set 1
.config {
    side_base=PIN
    out_shift_right=0
    autopull=1 pull_thresh=24
    div=6
}
.wrap_target
bitloop:
    out x, 1        side 0 [11]     ; 12 ticks low (T1L)
    jmp !x do_zero  side 1 [4]      ; 5 ticks high (T0H, first part of T1H)
do_one:
    jmp bitloop     side 1 [7]      ; a 1: 8 more ticks high (T1H = 13)
do_zero:
    nop             side 0 [7]      ; a 0: 8 more ticks low (T0L = 12 + 8)
.wrap
