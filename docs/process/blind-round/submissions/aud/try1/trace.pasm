; AUD trace port. Side pin = AUDCK (P0), OUT pins = AUDSYNC, AUDATA0-3 (P1-P5).
; Symbols of 5 bits, 6 per word. AUDCK = 4 clocks per period, high 2. Never stalls.
.side_set 1
.config { div=2 side_base=0 set_base=1 set_count=5 out_base=1 out_count=5 pull_thresh=30 in_shift_right=0 }
    set pins, 7 side 0          ; AUDSYNC 1, AUDATA 0011
    set pindirs, 0x1F side 0
    set x, 7 side 0
    in x, 5 side 0
    in x, 5 side 0
    in x, 5 side 0
    in x, 5 side 0
    in x, 5 side 0
    in x, 5 side 0
    mov x, isr side 0           ; six idle symbols
    mov osr, x side 0
.wrap_target
    out pins, 5 side 1
    pull ifempty noblock side 0 ; nothing queued: six idle symbols from X
.wrap
