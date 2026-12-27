; Instructions : 26 (of 256)
; Engines/pins : 2 engines: this program on engine 0. Line port SDATA_OUT (P2), SET pin SYNC (P1). Engine 1 runs ac97_capture.pasm.
; Timing       : one BIT_CLK = 625/128 clocks (divider 4 + 226/256), ticks on the predicted rising edges.
; Oracle       : published blind-round judge(s) ac97 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; AC-link output. One tick = one BIT_CLK period (625/128 clocks), ticks fall on the predicted rising edges.
; Line port = SDATA_OUT (P2), SET pin = SYNC (P1). A frame is two words: positions 0-31 and 32-55, first in bit 0.
.config { div_int=4 div_frac=226 set_base=1 set_count=1 out_base=2 out_count=1 }
    set pins, 0
    set pindirs, 1
    cfg coder_tx mode=nrz en
    set y, 0
    set x, 1                    ; idle frame: only the valid bit
    mov osr, x
frame:
    set pins, 1                 ; tick 0
    out line, 32                ; tick 1: position 0
    irq set 1                   ; tick 2
    setr tmr, 251               ; tick 3
    nop [11]
    set pins, 0                 ; tick 16
    mov osr, y
    out line, 24                ; waits for room
    set y, 1
    set x, 1
    pull noblock                ; next frame, or the idle frame from X
    mov x, osr
    jmp x!=y command
    set y, 0
    jmp ready
command:
    pull block                  ; its second word is at most one SPI word (53 ticks) behind
    mov y, osr
    irq set 0
ready:
    mov osr, x
    wait 1 irq 7 timeout frame  ; flag 7 is never set: ends exactly at tick 255
