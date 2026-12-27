; Instructions : 11 (of 256)
; Engines/pins : 1 engine. Forward frame on P0 (OUT and SET base).
; Timing       : 10 ticks of 5000 clocks per bit (1200 baud Manchester line).
; Oracle       : published blind-round judge(s) dsi (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; DSI forward frame. One word = 21 line levels, first level in bit 0. 10 ticks of 5000 clocks per bit.
.config { div=2 out_base=0 out_count=1 set_base=0 set_count=1 }
    set pins, 0
    set pindirs, 1
    setr div, 5000
next:
    pull block
    push block                  ; report: the start bit begins on the next-but-one tick
    set x, 20
bit:
    out pins, 1 [8]
    jmp x-- bit
    nop [31]                    ; settling time: 64 ticks = 320000 clocks
    nop [31]
    jmp next
