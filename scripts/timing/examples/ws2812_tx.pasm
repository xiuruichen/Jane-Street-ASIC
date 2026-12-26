; .pintiming high_of_a_0: pin 14 from bitloop+1 to do_zero = 400 ns +- 150 ns
; .pintiming high_of_a_1: pin 14 from bitloop+1 to bitloop = 800 ns +- 150 ns
; .pintiming low_of_a_0: pin 14 from do_zero to bitloop+1 = 850 ns +- 150 ns fed
; .pintiming low_of_a_1: pin 14 from bitloop to bitloop+1 = 450 ns +- 150 ns fed
; Instructions : 4 (of 256)
; Engines/pins : 1 engine. DIN = P14 via side-set.
; Timing       : 800 kHz, T0H 375 ns, T1H 750 ns, +-150 ns; latch gap at least 280 us.
; .timing bit = 75 clk at bitloop
; Oracle       : sigrok-cli rgb_led_ws281x plus pulse timing check (test_fw_ws2812.py).
; Spec         : WS2812B datasheet
;
; WS2812 / NeoPixel transmitter, 800 kHz, 24-bit GRB from the TX FIFO.
;
; Protocol : one wire, bit period 1.25 us: a 0 is high T0H then low, a 1 is
;            high T1H then low; low >= 280 us latches the frame
;            (WS2812B datasheet; the original WS2812 needed 50 us).
; Pins     : DIN = PIN (default P14 = uo_out[4]) via side-set (side_base=PIN).
; Config   : div = 7.5 clks per tick (7 + frac 128/256), 10 ticks per bit =
;            75 clks = 1.25 us at 60 MHz. Autopull at 24 bits, shift left
;            (MSB first): the host pushes pixel words as 0xGGRRBB00
;            (GRB << 8), i.e. the 24 colour bits in OSR[31:8].
; Timing   : T0H = 3 ticks = 375 ns, T0L = 7 ticks = 875 ns,
;            T1H = 6 ticks = 750 ns, T1L = 4 ticks = 500 ns; spec is
;            T0H 400, T0L 850, T1H 800, T1L 450 ns, each +-150 ns.
; Cost     : 4 instructions (of 256). The classic 3-instruction PIO loop
;            plus the wrap; the stall for the next pixel (empty FIFO) holds
;            the line low because the stalled OUT carries side 0.
; Wrap     : .wrap_target/.wrap close the loop at zero cost.
; Limits   : the latch gap is simply the time the FIFO stays empty; the host
;            must leave >= 280 us between frames.
.define PIN 14
.side_set 1

.config {
    side_base=PIN
    out_shift_right=0
    autopull=1 pull_thresh=24
    div=7.5
}
.wrap_target
bitloop:
    out x, 1        side 0 [3]      ; shift the next bit; 4 ticks low (T3)
    jmp !x do_zero  side 1 [2]      ; 3 ticks high (T1); branch on the bit
do_one:
    jmp bitloop     side 1 [2]      ; a 1: 3 more ticks high (T2)
do_zero:
    nop             side 0 [2]      ; a 0: 3 ticks low (T2)
.wrap
