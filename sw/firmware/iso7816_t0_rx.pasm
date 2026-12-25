; Smart card reader, receive side: ISO/IEC 7816-3 T=0 characters with the parity error signal.
;
; Instructions : 19 (of 256)
; Engines/pins : 1 engine. P0 = I/O, open drain with a pull-up. The engine only ever pulls it low. A 5 V
;                card needs a level shifter: the pins are not 5 V tolerant.
; Protocol     : 1 etu per bit: start bit (low), 8 data bits, even parity. Direct convention: high = 1, least
;                significant bit first. The line then stays high until 12 etu after the start edge or longer.
;                After a parity error the reader pulls I/O low, and the card sends the character again.
;                Inverse convention (first character 3F) is not supported: it reads as a parity error.
; Host         : one RX word per character, received again or not: bits 7:0 data, bit 8 parity bit, bit 9 = 1 for
;                a parity error. The host interprets the characters. Card clock, reset, supply and the
;                transmit direction are not part of this program.
; Timing       : 1 etu = 372 periods of a 3.75 MHz card clock = 16 ticks = 5952 clk. Bits are sampled once, in
;                the middle. The error signal starts 10.5 etu after the start edge and lasts 1.25 etu. The
;                next start edge may come 12 etu after the last one. The host must read in time: while the RX
;                FIFO is full the program does not receive. The card clock must be within 1 % of 3.75 MHz.
; Sources      : ISO/IEC 7816-3 was not read (it is sold). ETSI TS 102 221 V18.4.0, read: 7.2.1 (character, sampling
;                at the middle +-0.2 etu) and 7.2.2.4 (error signal at 10.5 +-0.2 etu for 1 to 2 etu, the sender
;                looks at 11 +-0.2 etu and repeats 2 etu or more later).
; Oracle       : sw/tests/test_fw_iso7816.py, a card model in Python.
.define IO 0
.config {
    in_base=IO set_base=IO set_count=1 out_base=IO out_count=1
    jmp_pin=IO
    in_shift_right=1 push_thresh=32
    div=372
}
    set pins, 0                     ; the level is always low; the direction pulls or releases the line
    set pindirs, 0
    mov osr, ~null                  ; source of a 1 bit
    set x, 8                        ; 8 data bits and parity
    set y, 0                        ; parity of all bits so far
.wrap_target
    wait 0 pin 0 [22]               ; start edge, seen up to 2 ticks late; next instruction near 1.5 etu
bit:
    jmp pin one                     ; one sample per bit, every 16 ticks
    in null, 1
    jmp next
one:
    in osr, 1
    xor y, 1
next:
    jmp x-- bit [12]
    mov pindirs, y                  ; 10.5 etu: pull low if the number of ones is odd
    in y, 1
    in null, 22
    set x, 8
    set y, 0 [15]
    set pindirs, 0                  ; 11.75 etu: release
    push block
.wrap
