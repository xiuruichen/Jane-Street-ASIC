; Instructions : 34 (of 256)
; Engines/pins : 1 engine. Field/MOD output P0 (OUT and SET base), reader input P1 (IN base).
; Timing       : one tick = one 125 kHz RF cycle = 480 clocks, never re-phased.
; Oracle       : corrected blind-round judge em4305 (docs/process/blind-round/tests-corrected), on the model and RTL. The sealed
;                judge fails this program because of a fault in its sigrok step (results.md, "The EM4305 failure")
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; EM4305 reader. One tick = 1 RF cycle = 480 clocks, never re-phased, so every MOD edge is on one RF grid.
; Word 0: [0] read, [6:1] bits-1, then the frame bits, inverted, first bit first, across words.
.config { div=2 out_base=0 out_count=1 set_base=0 set_count=1 in_base=1 autopull=1 autopush=1 }
    set pins, 0
    set pindirs, 1
    setr div, 480
next:
    pull block
    out y, 1
    out x, 6
    set pins, 1 [31]            ; first stop field: 48 RF high
    nop [15]
    set pins, 0 [16]            ; 17 RF low
bit:
    out pins, 1 [14]            ; logic 0: 15 RF high. Logic 1: low
    set pins, 0 [15]
    jmp x-- bit                 ; 32 RF
    jmp !y written
    setr tmr, 2500
    nop [31]                    ; the answer starts 125 RF after the frame
    nop [31]
    nop [31]
    wait 0 pin 0 timeout fail   ; first answer bit is 0: low, then high in its middle
    wait 1 pin 0 timeout fail
    set x, 51 [22]              ; 24 RF after the middle of a bit is the first half of the next bit
sample:
    in pins, 1
    wait 1 edge any timeout fail [22]
    jmp x-- sample
    push block
    jmp next [31]
fail:
    mov isr, ~null
    push block
    mov isr, ~null
    push block
    jmp next [31]
written:
    push block
    set x, 23
rest:
    jmp x-- rest [31]           ; 768 RF = 6.1 ms
    jmp next
