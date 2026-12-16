; SSI (synchronous serial interface) absolute encoder read: clock out, Gray code in, Gray to binary in firmware.
;
; Instructions : 16 (of 256)
; Engines/pins : 1 engine. CLK = P0 (SET PINS, idle high), DATA = P8 (input, idle high).
; Protocol     : clock idle high. The first falling edge latches the position in the encoder (it starts its
;                monoflop); after every rising edge it shifts out the next bit, MSB first. The master reads each
;                bit after the rising edge. After the last clock the encoder holds the line low for its monoflop
;                time tm and then returns the data line high; the master waits more than tm (64 us here)
;                before the next read. The position is Gray coded: binary[i] = binary[i + 1] xor gray[i].
; Host         : one TX word per read (the value is ignored). One RX word per read: the BITS-bit binary position.
; Timing       : tick = 1 us (div 60). The clock is low for 1 us and high for 7 us (125 kHz, inside the
;                100 kHz to 2 MHz of SSI), the data bit is read 2 us after the rising edge.
; Oracle       : an encoder model written from the SSI description in the test (monoflop, Gray code, data
;                changes after each rising edge) that sees only the clock line; positions come from a counter.
; Spec         : SSI as described in the Stegmann / Hengstler SSI application notes (no formal standard).
.define BITS 13
.config {
    div=60
    set_base=0 set_count=1
    in_base=8
    in_shift_right=0
    push_thresh=BITS
}
    set pindirs, 1
    set pins, 1
.wrap_target
    pull block
    set y, 0                        ; running xor = binary bit
bit:
    set pins, 0                     ; first falling edge latches, later ones just clock
    set pins, 1                     ; rising edge: the encoder shifts out the next bit
    nop                             ; 2 us after the rising edge the bit is stable
    mov x, pins
    and x, 1
    xor y, x
    in y, 1                         ; binary bit, MSB first
    jmp isrf done
    jmp bit
done:
    push block
    nop [31]                        ; 64 us: longer than the monoflop time
    nop [31]
.wrap
