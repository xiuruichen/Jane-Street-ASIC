; Instructions : 8 (of 256)
; Engines/pins : 1 engine. RX = P11.
; Timing       : 1 Mbaud, 4 ticks per bit, first sample 6 to 7 ticks after the start edge.
; .timing bit = 60 clk
; Oracle       : word check against the transmitted bytes (test_spi_e2e.py). Older software UART, superseded by uart_rx_line.pasm.
; Spec         : UART 8N1
;
; UART RX, 8N1, LSB first. Input pin P11 (ui_in[3]): in_base = 11, so "pin 0".
; Four ticks per bit: baud=1000000 at fclk=60 MHz gives div = 15 clks per tick.
; The start edge is seen within one tick; the first sample lands 6..7 ticks after
; the edge (middle of data bit 0 at tick 6), then one sample every 4 ticks.
; Each received byte is pushed right-justified (ISR[7:0]) into the RX FIFO.
; With rx_dest set by the host the word moves to another engine (UART bridge).
.config {
    in_base=11
    baud=1000000 fclk=60000000 ticks_per_bit=4   ; div = 15 clks per tick
}

.wrap_target
    wait 0 pin 0                ; start bit
    set x, 6 [4]                ; WAIT consumed one tick; first sample at tick 6
bit:
    in pins, 1 [2]              ; sample, then 2 more ticks
    jmp x-- bit                 ; 4 ticks per bit
    in pins, 1                  ; bit 7 at tick 34; skip the last loop delay
    in null, 24                 ; shift the byte down to ISR[7:0]
    push block
    wait 1 pin 0                ; rearm during stop, before next start at tick 40
.wrap
