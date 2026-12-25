; Instructions : 24 (of 256)
; Engines/pins : 1 engine. SDA P0 (OUT and IN base, pulled low or released), SCL P1 (side pin, driven).
; Timing       : tick = 0.1 us (divider 6), SCL about 555 kHz.
; Oracle       : published blind-round judge(s) pca9571 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; I2C master, tick = 0.1 us, SCL about 555 kHz. SDA (P0) is only pulled low or released, SCL (P1, side pin) is driven.
; One word per byte, from bit 31: START first, 9 bits (1 = pull SDA low), STOP after it.
; Answers the 9 levels of SDA for each byte, and one more word after a STOP.
.side_set 1
.config { div=6 side_base=1 set_base=0 set_count=1 out_base=0 out_count=1 in_base=0 in_shift_right=0 out_shift_right=0 }
    set pindirs, 0 side 1
    set pins, 0 side 1
idle:
    pull block side 1
    out y, 1 side 1             ; the first byte always has a START
start:
    set pindirs, 1 side 1 [7]
byte:
    set x, 8 side 0 [1]
bit:
    out pindirs, 1 side 0 [7]
    nop side 1 [3]
    in pins, 1 side 1 [3]
    jmp x-- bit side 0 [1]
    push block side 0
    out y, 1 side 0
    jmp !y more side 0
    set pindirs, 1 side 0 [7]   ; STOP
    nop side 1 [7]
    set pindirs, 0 side 1 [15]
    push block side 1
    jmp idle side 1
more:
    pull block side 0
    out y, 1 side 0
    jmp !y byte side 0
    set pindirs, 0 side 0 [7]   ; repeated START
    nop side 1 [7]
    jmp start side 1
