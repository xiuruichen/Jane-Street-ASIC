; Instructions : 36 (of 256)
; Engines/pins : 1 engine. CE P0 (SET), CLK P1 (side pin), data D P2 (OUT and IN pin).
; Timing       : tick = 1 us (divider 60).
; Oracle       : published blind-round judge(s) sda2506 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
; SDA 2506 host. Tick = 1 us. Side pin = CLK (P1), SET pin = CE (P0), OUT/IN pin = D (P2).
; Word: [4:0] bits-1, [5] read, then the control word bits, then [1] second phase (write with D = 0).
.side_set 1
.config { div=60 side_base=1 set_base=0 set_count=1 out_base=2 out_count=1 in_base=2 }
    set pins, 1 side 0
    set pindirs, 1 side 0
next:
    pull block side 0
    out x, 5 side 0
    out y, 1 side 0 [7]
bit:
    out pins, 1 side 0
    mov pindirs, ~null side 0 [2]
    nop side 1 [3]
    nop side 0 [3]              ; the bit is taken at this falling edge
    jmp x-- bit side 0 [1]
    jmp !y program side 0
    mov pindirs, null side 0 [5]    ; readout: release D, then CE low
    set pins, 0 side 0 [7]
    set x, 7 side 0
    nop side 1 [3]
    nop side 0 [7]
read:
    in pins, 1 side 1 [3]       ; sampled as CLK rises
    jmp x-- read side 0 [7]
    set pins, 1 side 0 [7]
    push block side 0
    jmp next side 0
program:
    out y, 1 side 0
phase:
    nop side 0 [5]
    set pins, 0 side 0 [7]
    nop side 1 [3]              ; start pulse
    setr tmr, 10200 side 0      ; 10.2 ms after its falling edge
busy:
    jmp tmr_z done side 0
    jmp busy side 0
done:
    set pins, 1 side 0 [5]
    jmp !y finish side 0
    mov pins, null side 0 [5]   ; second phase: D = 0
    set y, 0 side 0
    jmp phase side 0
finish:
    mov pindirs, null side 0 [5]
    push block side 0
    jmp next side 0
