; Write-only SPI mode 0: each chained RX byte becomes an MSB-first frame.
; P0 SCK, P1 MOSI, P2 active-low CS. No return FIFO to drain.
; At 60 MHz, 4 clocks per bit = 15 MHz. Idle indefinitely between frames.
; .timing bit = 4*TICK clk
.define TICK 1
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
