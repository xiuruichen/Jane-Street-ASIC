; Instructions : 9 (of 256)
; Engines/pins : 1 engine. Key output P0 (OUT and SET base).
; Timing       : one unit = 24 ticks of 250 clocks = 6000 clocks (100 us).
; Oracle       : published blind-round judge(s) morse (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; Morse keyer. One word = [4:0] units-1, then up to 27 key levels, first in bit 5.
; One unit = 24 ticks of 250 clocks = 6000 clocks, exact also across words.
.config { div=2 out_base=0 out_count=1 set_base=0 set_count=1 }
    set pins, 0
    set pindirs, 1
    setr div, 250
next:
    pull block                  ; 1
    push block                  ; 1  report: this word starts
    out x, 5 [1]                ; 2
unit:
    out pins, 1 [18]            ; 19
    jmp !x next                 ; 1  (last unit: 19+1+4 = 24)
    jmp x-- unit [3]            ; 4  (19+1+4 = 24)
