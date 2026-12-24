; Instructions : 33 (of 256)
; Engines/pins : 1 engine. I/O = P0 (open drain: the latch stays 0, PINDIRS alone drives it low;
;                the card and a pull-up hold it high). in_base = out_base = set_base = jmp_pin = P0.
; Protocol     : ISO/IEC 7816-3 T=0 character receive, direct convention. A character is a start bit (0),
;                8 data bits LSB first, an even parity bit, then a 2 etu guard. On a parity error the
;                reader pulls I/O low from 10.5 etu after the start bit leading edge for 1.5 etu; the card
;                samples at 11 etu and sends the character again. The ATR is a run of these characters.
; Host         : two RX words per character: the data byte (bits 7:0), then a status word (0 = parity good,
;                1 = parity error, error signal sent).
; Timing       : tick = 1/16 etu = 372 clks (1 etu = 16 ticks = 5952 clks at 60 MHz, card CLK 3.75 MHz).
;                Bit k sampled at 1.5 + k etu; parity sampled at 9.5 etu; error signal from 10.5 etu.
; Oracle       : card model in test_fw_iso7816.py, written from the error signalling
;                clause of ETSI TS 102 221 (see Spec). Shares no code or constants with this file.
; Spec         : ETSI TS 102 221 V18.4.0 (2026-05), clause 7.2.2.4 "Error detection and correction" for T = 0: I/O low at
;                10.5 +- 0.2 etu for 1 to 2 etu, sender checks at 11 +- 0.2 etu and repeats after at least 2 etu.
;                It restates ISO/IEC 7816-3, which is not free to read and was not opened.
.define IO 0
.config {
    in_base=IO out_base=IO out_count=1 set_base=IO set_count=1
    jmp_pin=IO
    in_shift_right=1
    div=372
}
    set pins, 0                     ; open drain: the latch stays low, PINDIRS releases or pulls low
    set pindirs, 0                  ; released: the card drives, the pull-up holds high
.wrap_target
char:
    set x, 6                        ; 7 passes for bits 0..6
    set y, 0                        ; XOR of the data ones
    wait 0 pin 0 [23]               ; start bit edge; the next op starts 24 ticks later = 1.5 etu (bit 0)
bit:
    in pins, 1                      ; sample the bit (16 ticks per bit)
    jmp pin one
    jmp tail
one:
    xor y, 1
tail:
    jmp x-- bit [12]
    in pins, 1                      ; bit 7, unrolled
    jmp pin one7
    jmp tail7
one7:
    xor y, 1
tail7:
    nop [11]
    jmp y-- even1                   ; y != 0: odd number of data ones, so P must be 1
    jmp pin errp                    ; y == 0: P must be 0; P = 1 is an error (sampled at 9.5 etu)
    nop [20]                        ; good, expected P = 0
    set x, 0
    jmp done
even1:
    jmp pin okp                     ; y != 0: P = 1 is good
errp:                               ; error path, entered at tick 153 from both branches
    nop [14]                        ; drive from tick 168 = 10.5 etu
    set pindirs, 1 [21]             ; I/O low for 24 ticks (22 + set x + jmp) = 1.5 etu
    set x, 1
    jmp done
okp:
    nop [20]
    set x, 0
    jmp done
done:
    set pindirs, 0                  ; release I/O
    in null, 24                     ; data byte: first sampled bit lands in ISR[0]
    push block
    mov isr, x                      ; status word
    push block
.wrap
