; Instructions : 14 (of 256)
; Engines/pins : 1 engine. Chip select P0 (SET), side pin SCK (P1), OUT pin SDI (P2), IN pin SDO (P3). Used by two blind submissions with identical programs.
; Timing       : SPI mode 0, SCK low 16 clocks and high 16.
; Oracle       : published blind-round judge(s) mrf24j40, rfm12 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; SPI mode 0 frame, one word per frame, MSB first: [31:27] clocks-1, then the bits to send.
; SET pin = chip select (P0), side pin = SCK (P1), OUT pin = SDI (P2), IN pin = SDO (P3).
; SCK is low 16 clocks and high 16. SDO is taken as SCK rises. Answers all bits taken, last in bit 0.
.side_set 1
.config { div=2 side_base=1 set_base=0 set_count=1 out_base=2 out_count=1 in_base=3 in_shift_right=0 out_shift_right=0 }
    set pins, 1 side 0
    mov pins, null side 0
    set pindirs, 1 side 0
    mov pindirs, ~null side 0
next:
    pull block side 0
    out x, 5 side 0
    set pins, 0 side 0 [3]
bit:
    out pins, 1 side 0 [7]
    in pins, 1 side 1 [5]
    jmp x-- bit side 1 [1]
    nop side 0 [7]
    set pins, 1 side 0 [7]
    push block side 0
    jmp next side 0
