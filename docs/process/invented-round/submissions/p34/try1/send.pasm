; Quintflip, probe. L0..L4 on P0..P4.
; Queue: symbols - 1, then the wire levels after each symbol, 5 bits each, six to a word, first one lowest.
.config { out_base=0 out_count=5 push_thresh=32 pull_thresh=30 out_shift_right=true }
    mov pins, null
    mov pindirs, ~null
frame:
    pull block
    mov y, osr
    pull block
    mov pins, ~null
    setr tmr, 88                ; first symbol 90 after the opening
sym:
    wait 1 irq 7 timeout go
go:
    out pins, 5
    jmp y-- more
    setr tmr, 86                ; rest 90 after the last symbol
    wait 1 irq 7 timeout rest
rest:
    mov pins, null
    irq set 0
    set x, 9
pause:
    nop [31]
    jmp x-- pause
    jmp frame
more:
    setr tmr, 26                ; next symbol after 30
    pull ifempty block
    jmp sym
