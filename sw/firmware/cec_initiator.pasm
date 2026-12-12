; HDMI-CEC initiator: sends a message block by block and reports the follower's ACK for each block.
;
; Instructions : 38 (of 256)
; Engines/pins : 1 engine. CEC = P0 (open drain through SET PINDIRS, the pin value stays 0), read through IN_BASE/jmp_pin.
; Protocol     : HDMI-CEC 1.4 on the single wire. Start bit: low 3.7 ms, high 0.8 ms. Data bit: 1 = low 0.6 ms,
;                0 = low 1.5 ms, 2.4 ms per bit. A block is 8 data bits (MSB first), the EOM bit (1 = last block)
;                and the ACK bit, which the initiator sends as a 1 (low 0.6 ms) and then samples 1.05 ms after the
;                falling edge: a follower that accepts the block holds the line low, so low means ACKed.
; Host         : TX words, one per block: start << 10 | byte << 2 | eom << 1. start = 1 only on the first block of a
;                message (the next blocks follow with the bit time unbroken). RX: one word per block, 1 = the block
;                was ACKed (line low at the sample point), 0 = not ACKed. The host leaves the 7 bit times of signal free
;                time before a new message.
; Timing       : tick = 50 us (div 3000 at 60 MHz); a bit is 48 ticks. Everything is software timed through the
;                delay field, one slot per tick.
; Oracle       : sigrok-cli cec on the bus trace, plus a follower model in the test that measures every low and
;                total time against the CEC timing windows (self-written, labelled in docs/protocols.md).
; Spec         : HDMI 1.4 specification supplement 1 (CEC), chapter 5 signalling and bit timing.
.define DIV 3000

.config {
    set_base=0 set_count=1
    in_base=0 jmp_pin=0
    out_shift_right=0
    div=DIV
}
    set pins, 0                     ; the pin value is 0: driving means pulling low
    set pindirs, 0
.wrap_target
top:
    pull block
    out null, 21                    ; the 11 block bits are left: start, byte, eom, spare
    out x, 1
    jmp !x bit_first                ; no start bit: the block follows the previous one
    set pindirs, 1 [31]             ; start bit: low 74 ticks = 3.7 ms
    nop [31]
    nop [9]                         ; (start low)
    set pindirs, 0 [13]             ; high 0.8 ms (the start bit is 90 ticks)
bit_first:
    set y, 8                        ; 8 data bits and the EOM bit
bit:
    out x, 1
    set pindirs, 1                  ; falling edge, t = 0
    jmp !x zero
    nop [9]                         ; a 1: low 12 ticks (0.6 ms)
    set pindirs, 0 [31]             ; high for the rest of the bit
    nop [1]                         ; (one high)
    jmp y-- bit
    jmp ack
zero:
    nop [27]                        ; a 0: low 30 ticks (1.5 ms)
    set pindirs, 0 [15]
    jmp y-- bit
    jmp ack
ack:
    set pindirs, 1                  ; ACK bit: the initiator sends a 1
    nop [10]
    set pindirs, 0
    nop [7]
    jmp pin nack                    ; t = 21, 1.05 ms after the falling edge: high = nobody pulled it low
    set y, 1
    jmp done
nack:
    set y, 0 [1]
done:
    mov isr, y
    push block
    jmp !x more                     ; x holds the EOM bit
.wrap
more:
    pull block
    out null, 22                    ; a continuation block: the start flag is dropped
    nop [15]
    jmp bit_first
