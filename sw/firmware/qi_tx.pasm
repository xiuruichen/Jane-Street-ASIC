; Qi wireless-charging communication, receiver to charger: differential bi-phase (DBP) at 2 kHz, 11 bit bytes.
;
; Instructions : 12 (of 256)
; Engines/pins : 1 engine. Output PIN = P14 (OUT PINS), idle low (the demodulated data line of the receiver coil).
; Protocol     : bit rate 2 kHz (500 us per bit, accurate to 1 %). Differential bi-phase: the line toggles at every bit
;                boundary and, for a 1, once more in the middle of the bit; a 0 has only the boundary edge. A byte is 11 bits:
;                start bit 0, 8 data bits LSB first, an odd parity bit, stop bit 1. A packet is a preamble of at least 4 ones
;                (11 to 25 bits are sent by real receivers), a header byte (it sets the message length), the message and a
;                checksum byte (the XOR of all the earlier bytes).
; Host         : one TX word per 11 bit frame, sent LSB first: bit 0 = start bit (0), bits 8:1 = data, bit 9 = parity, bit 10 =
;                stop bit (1). A preamble is a frame word of 0x7FF (eleven 1 bits), the host sends two of them before the header.
;                The host builds the frames (parity and checksum are protocol content; the firmware is the line encoder).
; Method       : half a bit = 15 ticks (tick = 16.667 us = 1000 clks). Every bit is 30 ticks, the boundary edge at tick 2 and the
;                mid-bit edge at tick 17, so edges are exact in ticks. The next frame word is loaded by autopull inside the OUT of
;                its first bit (no extra tick); an empty ring stalls the line at its present level.
; Timing       : bit period 500 us (30 ticks of 16.667 us), boundary edge at tick 2 and mid-bit edge at tick 17 of each bit.
; Oracle       : sigrok-cli qi decodes the packets (bytes, parity and stop bits, header, checksum "OK").
;                Spec: Wireless Power Consortium Qi v1.2, Communications Interface.
.define PIN 14
.define DIV 1000                    ; clks per tick: 16.667 us at 60 MHz, so half a bit is 15 ticks

.config {
    out_base=PIN out_count=1
    out_shift_right=1
    autopull=1 pull_thresh=11
    div=DIV
}
    mov pindirs, ~null
    set y, 0
    mov pins, y
.wrap_target
bit:
    out x, 1                        ; autopull loads the next 11 bit frame when the last one is used up
    xor y, 1
    mov pins, y [9]                 ; bit boundary edge at tick 2
    jmp !x zero
    xor y, 1                        ; a 1: the mid-bit edge at tick 17
    nop [2]
    mov pins, y [11]
    jmp bit
zero:
    nop [16]
.wrap
