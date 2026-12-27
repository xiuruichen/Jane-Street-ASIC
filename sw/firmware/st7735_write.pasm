; Instructions : 14 (of 256)
; Engines/pins : 1 engine. Side pin SCL (P1), SET pin CSX (P0), OUT pins SDA and D/CX (P2, P3).
; Timing       : divider 2; SCL 8 clocks per bit.
; Oracle       : published blind-round judge(s) st7735 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; ST7735 4-line write. Side pin = SCL (P1), SET pin = CSX (P0), OUT pins = SDA, D/CX (P2, P3).
; One word per byte, from bit 31: 8 pairs (D/CX, SDA), then 1 = last byte of the transfer. SCL = 8 clocks.
.side_set 1
.config { div=2 side_base=1 set_base=0 set_count=1 out_base=2 out_count=2 out_shift_right=0 }
    set pins, 1 side 0
    mov pins, null side 0
    set pindirs, 1 side 0
    mov pindirs, ~null side 0
next:
    pull block side 0
    set x, 7 side 0
    set pins, 0 side 0 [3]
bit:
    out pins, 2 side 0 [1]
    jmp x-- bit side 1 [1]
    out x, 1 side 0 [1]
    jmp !x next side 0
    set pins, 1 side 0 [3]
    push block side 0
    jmp next side 0
