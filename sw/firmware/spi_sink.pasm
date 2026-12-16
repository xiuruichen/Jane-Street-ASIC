; Write-only SPI mode 0: each chained RX byte becomes an MSB-first frame.
; P0 SCK, P1 MOSI, P2 active-low CS. No return FIFO to drain.
; At 60 MHz, 8 clocks per bit = 7.5 MHz (TICK 2, the divider minimum). Idle indefinitely between frames.
; .timing bit = 4*TICK clk
; Instructions : 10 (of 256)
; Engines/pins : 1 engine. P0 SCK, P1 MOSI, P2 CS_n (all driven).
; Timing       : 4 ticks per bit at TICK = 2: 7.5 Mbit/s at 60 MHz.
; Oracle       : the SPI byte stream is decoded again from the pins in the SPI replay test (test_spi_e2e.py chain case).
.define TICK 2
.side_set 1
.config {
    side_base=0 out_base=1 out_count=1 set_base=1 set_count=2
    div=TICK out_shift_right=0
}
    set pins, 2 side 0
    set pindirs, 3 side 0
.wrap_target
    pull block side 0
    out null, 24 side 0
    set x, 7 side 0
    set pins, 0 side 0 [1]
bit:
    out pins, 1 side 0 [1]
    jmp x-- bit side 1 [1]
    nop side 0 [1]
    set pins, 2 side 0
.wrap
