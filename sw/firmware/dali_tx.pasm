; DALI forward frame transmitter (Manchester, 1200 baud).
;
; Instructions : 11 (of 256)
; Engines/pins : 1 engine. DALI TX = PIN (default P14) from the TX line coder (Manchester,
;                idle high). The bus interface (open-drain driver) is outside the chip.
; Protocol     : forward frame = start bit (1) + 8 address bits + 8 data bits, MSB
;                first, then at least 2 bit times of idle (stop). Bit time 833 us, a
;                1 is low then high, a 0 high then low (IEC 62386-101). The firmware
;                adds the start bit and the stop time and waits the inter-frame gap.
; Host         : one TX word per frame = address << 8 | data.
; Timing       : two coder slots per bit, tick = 416.7 us (div = fclk / 2400); after
;                the frame has drained from the coder the line idles for 32 ticks = 13.3 ms,
;                which covers the 2 stop bit times (4 ticks) and the 9.17 ms (22 Te) minimum
;                between forward frames of IEC 62386; the test measures the real idle.
; Oracle       : sigrok-cli dali (active-low polarity). Spec: IEC 62386-101.
.define PIN 14
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    out_shift_right=0 in_shift_right=0
    baud=2400 fclk=FCLK
}
    cfg coder_tx mode=manch idle en
.wrap_target
    pull block
    mov isr, null
    set x, 1
    in x, 1                         ; start bit
    in osr, 16                      ; address and data, MSB first
    mov osr, isr
    out null, 15
    out line, 17
drain:
    jmp !ltx_empty drain            ; the frame has left the coder (it is buffered ahead)
    nop [31]                        ; stop and inter-frame gap: 32 slots of idle
.wrap
