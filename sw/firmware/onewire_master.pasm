; Instructions : 33 (of 256)
; Engines/pins : 1 engine. DQ = P0 (open drain: pulled low or released). Used by two blind submissions with identical programs.
; Timing       : regular speed, tick = 1 us (divider 60).
; Oracle       : published blind-round judge(s) ds243x, ds2408 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; 1-Wire master, regular speed, tick = 1 us. P0 is only pulled low or released.
; Word: [0] reset, [5:1] slots-1, then up to 24 bits, first in bit 6. A read slot is a write 1.
; Every word is answered: the level sampled in each slot (0 for a write 0), or the presence sample.
.config { div=60 set_base=0 set_count=1 in_base=0 }
    set pindirs, 0
    set pins, 0
next:
    pull block
    out y, 1
    out x, 5
    jmp !y slot
    set x, 22
    set pindirs, 1
low:
    jmp x-- low [29]            ; 691 us low
    set pindirs, 0 [31]
    nop [31]
    nop [2]
    in pins, 1                  ; presence, 67 us after the release
    set x, 14
high:
    jmp x-- high [31]           ; next low more than 540 us after the release
    push block
    jmp next
slot:
    out y, 1
    set pindirs, 1 [6]
    jmp !y zero
    set pindirs, 0 [3]          ; 8 us low
    in pins, 1 [31]             ; sampled 12 us after the falling edge
    nop [27]
    jmp x-- slot                ; 74 us
    push block
    jmp next
zero:
    nop [31]
    nop [23]
    set pindirs, 0 [6]          ; 64 us low
    in null, 1
    jmp x-- slot                ; 74 us
    push block
    jmp next
