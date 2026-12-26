; Instructions : 9 (of 256)
; Engines/pins : 1 engine. Segments a..g and dp on P0-P7 (OUT and SET base, 8 pins).
; Timing       : divider 30; each state held at least 960 clocks.
; Oracle       : published blind-round judge(s) seven_segment (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; Seven-segment driver. One word per state: [7:0] segments a..g,dp, [8] report when shown.
.config { div=30 out_base=0 out_count=8 set_base=0 set_count=8 }
    set pins, 0
    set pindirs, 0xFF
next:
    pull block
    mov pins, osr [31]          ; all eight pins in one clock, held at least 960 clocks
    out null, 8
    out x, 1
    jmp !x next
    push block                  ; the blank that ends the transaction is on the pins
    jmp next
