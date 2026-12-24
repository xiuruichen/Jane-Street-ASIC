; Instructions : 8 (of 256)
; Engines/pins : 1 engine. TX = P0 (OUT base, SET base).
; Timing       : UART 8N1, 1 Mbaud: 10 ticks of 6 clocks per bit, 600 clocks per byte.
; Oracle       : published blind-round judge(s) arm_tpiu (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; TRACESWO, UART 8N1 at 1 Mbaud: 10 ticks of 6 clocks per bit. One byte per word, exactly 600 clocks per byte.
.config { div=6 out_base=0 out_count=1 set_base=0 set_count=1 }
    set pins, 1
    set pindirs, 1
.wrap_target
    pull block                  ; tick 9 of the stop bit
    set x, 7                    ; tick 10
    set pins, 0 [9]
bit:
    out pins, 1 [8]
    jmp x-- bit
    set pins, 1 [7]
.wrap
