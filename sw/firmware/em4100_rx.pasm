; EM4100 RFID tag reader (125 kHz, RF/64 Manchester, demodulated tag stream).
;
; Instructions : 46 (of 256)
; Engines/pins : 1 engine, input only. DATA = P11 (in_base and jmp_pin), the demodulated tag signal.
; Protocol     : the tag repeats a 64-bit frame forever: 9 header ones, ten rows of 4 data bits + even row
;                parity, four column parity bits and a 0 stop bit. A bit is a mid-bit transition (rising = 1).
;                The firmware finds the mid-bit edges itself: after any edge it waits to see whether the next
;                edge comes within 0.75 bit (then it was a boundary pair and is skipped) or not (a mid-bit
;                edge), locks on that, and from then on resyncs on every mid-bit edge. Nine ones in a row
;                (the header; the data cannot hold more than 8) start a capture of the next 55 bits.
; Host         : RX words per frame: 32 bits (first bit on the wire in the top bit), then the last 23 bits
;                right-aligned. The host checks the parities (see test_fw_em4100.py). Every frame that was begun
;                gives exactly two words: if the card goes away in the middle, the missing bits are filled with
;                a wrong stop bit, so the host rejects this frame and the next pair of words is still a pair.
; Timing       : tick = T/16 (T = 512 us bit time at 125 kHz / 64), 32 us, div 1920 at 60 MHz. Each bit
;                costs about 16 ticks; an edge may come up to +-3 ticks late or early per bit without
;                losing lock, a lost lock (no edge for 8 ticks past the expected one) restarts the search.
; Oracle       : sigrok-cli em4100 on the tag waveform the test generates, plus an independent parity
;                checker (self-written, labelled in docs/protocols.md); planted faults are caught there.
; Spec         : EM Microelectronic EM4100 (64-bit, RF/64) data sheet.
; Polarity     : INVERT=0 takes a rising mid-bit edge as a 1, INVERT=1 a falling one. The RDM630 reader
;                module, and sigrok by default, use INVERT=1 (found by replaying recordings, test_fw_captures.py).
;                With INVERT=1 the captured bits also arrive inverted, and the host complements the two words.
.define DIV 1920
.define INVERT 0

.config {
    in_base=11 jmp_pin=11
    in_shift_right=0
    autopush=1 push_thresh=32
    div=DIV
}
.wrap_target
acquire:
    set y, 8
    mov isr, null
    jmp pin a_hi
    wait 1 pin 0                    ; any edge
    jmp a_gap
a_hi:
    wait 0 pin 0
a_gap:
    setr tmr, 10                    ; no second edge for 10 ticks (0.6 bit): the first was a mid-bit edge
    jmp pin g_hi
    wait 1 pin 0 timeout l_lo
    jmp acquire                     ; short gap: it was a boundary edge, try again
g_hi:
    wait 0 pin 0 timeout l_hi
    jmp acquire
l_lo:
    setr tmr, 8
    wait 1 pin 0 timeout acquire    ; next mid-bit edge
    jmp sbit
l_hi:
    setr tmr, 8
    wait 0 pin 0 timeout acquire
sbit:                               ; at a mid-bit edge; the level after it is the bit
    jmp pin s1 + (s0 - s1) * INVERT ; high: s1, or s0 for an inverted signal
    jmp s0 + (s1 - s0) * INVERT     ; low: the other one
s1:
    jmp y-- snext                   ; count ones; the ninth one ends the header
    jmp cap
s0:
    set y, 8                        ; a 0: restart the ones run
snext:
    nop [4]
    jmp pin sh
    setr tmr, 8
    wait 1 pin 0 timeout acquire
    jmp sbit
sh:
    setr tmr, 8
    wait 0 pin 0 timeout acquire
    jmp sbit
cap:
    set x, 54                       ; 55 bits follow: 50 payload and 5 trailer
cnext:
    nop [6]
    jmp pin ch
    setr tmr, 8
    wait 1 pin 0 timeout cut
    jmp cbit
ch:
    setr tmr, 8
    wait 0 pin 0 timeout cut
cbit:
    in pins, 1
    jmp x-- cnext
    push block                      ; the last 23 bits; still in lock, so look for the next header
    jmp s0
cut:                                ; the signal stopped inside a frame: x + 1 bits are missing
    set y, 1 - INVERT
fill:
    in y, 1
    jmp x-- fill
    push block
.wrap
