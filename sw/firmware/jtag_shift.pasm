; Instructions : 9 (of 256)
; Engines/pins : 1 engine. Side pin TCK (P0), OUT pins TMS, TDI (P1, P2), IN pin TDO (P3). Used by two blind submissions with identical programs.
; Timing       : divider 2; TCK low 12 clocks and high 10.
; Oracle       : published blind-round judge(s) jtag_ejtag, jtag_stm32 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; JTAG shifter. Side pin = TCK (P0), OUT pins = TMS, TDI (P1, P2), IN pin = TDO (P3).
; Word 0: clocks-1. Then pairs (TMS, TDI), 16 per word, first in bits 1:0.
; Answers TDO of every clock, first in bit 0, 32 per word, then one more word with the rest (perhaps none).
; TCK is low 12 clocks and high 10. TDO is taken as TCK rises. TCK stays low while data is missing.
.side_set 1
.config { div=2 side_base=0 out_base=1 out_count=2 in_base=3 autopull=1 autopush=1 }
    mov pins, null side 0
    mov pindirs, ~null side 0
next:
    pull block side 0
    out x, 32 side 0
bit:
    out pins, 2 side 0 [5]
    in pins, 1 side 1 [2]
    jmp x-- bit side 1 [1]
    push block side 0
    jmp next side 0
