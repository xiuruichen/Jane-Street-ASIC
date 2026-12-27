; PLAIT, sensor head. PLA P0, PLB P1.
; Queue: events - 1, then events of 4 bits, eight to a word, first one lowest:
; bits 1..0 time since the event before (0: 60, 1: 100, 2: 160, 3: 440 ticks), bits 3..2 levels of both wires.
.config { out_base=0 out_count=2 push_thresh=32 pull_thresh=32 out_shift_right=true }
    mov pins, null
    mov pindirs, ~null
frame:
    pull block
    mov y, osr
    out null, 32
event:
    pull ifempty block          ; 2 after the edge
    out x, 2
    jmp !x t0
    sub x, 1
    jmp !x t1
    sub x, 1
    jmp !x t2
    setr tmr, 209
    jmp go
t0:
    setr tmr, 23
    jmp go
t1:
    setr tmr, 41
    jmp go
t2:
    setr tmr, 69
go:
    wait 1 irq 7 timeout ed
ed:
    out pins, 2
    jmp y-- event
    irq set 0
    set x, 7
rest:
    nop [31]
    jmp x-- rest
    jmp frame
