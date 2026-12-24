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
