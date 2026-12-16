; DCC (NMRA S-9.1 / S-9.2) packet transmitter for a model-railroad booster.
;
; Instructions : 35 (of 256)
; Engines/pins : 1 engine. P0 and P1 are the two complementary booster inputs (P0 high and P1 low is the
;                positive half of a bit, P0 low and P1 high the negative half).
; Protocol     : 14 preamble ones, then for every byte a packet start bit 0 (the first byte) or a data byte
;                start bit 0 (the others) followed by the 8 data bits MSB first, then a packet end bit 1.
;                A 1 is 58 us high and 58 us low, a 0 is 100 us high and 100 us low. The last byte of a
;                packet is the error detection byte (the XOR of the others); it is sent as given.
; Host         : per packet: the number of bytes N (2 to 6), then N byte words (address, instruction bytes,
;                error byte). Send the packets back to back (the track needs a signal at all times; use the
;                idle packet FF 00 FF to fill gaps).
; Timing       : tick = 2 us (div 120), every instruction is one tick. A 1 half is 29 ticks (58 us), a 0 half is
;                50 ticks (100 us). The loop instructions between two bits are counted into the low half
;                (the delay of the SET is shortened by their number), and the byte set-up of the next byte
;                runs inside the 100 us high half of the start bit, so every half is exact.
; Oracle       : an independent DCC decoder written from S-9.1 in the test: it reads the edge timestamps,
;                classifies every half bit (1: 52 to 64 us, 0: 90 to 10000 us, both halves of a bit equal),
;                finds the preamble (at least 10 ones), checks the start and end bits and the error byte.
; Spec         : NMRA S-9.1 (electrical standards) and S-9.2 (communications standard).
.define DIV 120
.config {
    div=DIV
    set_base=0 set_count=2
    out_shift_right=0 in_shift_right=0
    pull_thresh=8
}
.macro one lowdelay
    set pins, 1 [28]
    set pins, 2 [\lowdelay]
.endm
    set pindirs, 3
.wrap_target
    pull block
    mov x, osr
    sub x, 1                        ; bytes - 1 for the loop test
    set y, 13
pre:
    one 27                          ; low half 1 + 27 + the jmp = 29 ticks
    jmp y-- pre
bytes:
    set pins, 1                     ; start bit 0: the high half of 50 ticks also prepares the byte
    pull block
    mov isr, null
    in osr, 8
    in null, 24
    mov osr, isr                    ; the byte in the top 8 bits, osr count 0
    nop [31]
    nop [11]
    set pins, 2 [24]                ; low half: 25 + 23 + the two decode instructions = 50 ticks
    nop [22]
dec:
    out y, 1
    jmp !y b0
b1:
    set pins, 1 [28]                ; a 1: 29 ticks high
    set pins, 2 [24]                ; 25 + jmp osre, jmp dec, out, jmp !y = 29 ticks low
    jmp osre next_byte
    jmp dec
b0:
    set pins, 1 [24]                ; a 0: 50 ticks high
    nop [24]
    set pins, 2 [24]                ; 25 + 21 + the four loop instructions = 50 ticks low
    nop [20]
    jmp osre next_byte
    jmp dec
next_byte:
    nop                             ; the same four ticks as the bit loop
    nop
    jmp x-- bytes
    one 24                          ; packet end bit: 25 + pull, mov, sub, set = 29 ticks low
.wrap
