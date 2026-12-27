; TENDRIL, wire engine (E0). PA P0, PB P1, NOD P8, GRIP P13, NUDGE P14. 1 tick = 2 ticks of the sheet.
; Queue, per attempt: bit 31 | order pairs / 2 - 1, order line states (14 to a word), answer pairs / 2 - 1, word for E1. End: bit 31 alone.
; To E1: each line state of the answer (bits 31..30), its word, then 1 = abandoned, 2 = verdict acknowledged.
; Flags from E1: 1 KEEP, 2 QUIT, 3 AGAIN, 5 pause over. Flag 0: exchange over.
.config { in_base=0 out_base=0 out_count=2 set_base=13 set_count=2 autopush=true push_thresh=2 pull_thresh=28 in_shift_right=true out_shift_right=true }
.macro rise
    set pins, 3
    setr tmr, 745
    wait 1 gpio 8 timeout lost
.endm
.macro fall
    set pins, 1
    setr tmr, 745
    wait 0 gpio 8 timeout lost
.endm
    set pins, 0
    set pindirs, 3
    mov pindirs, null
attempt:
    pull block
    mov x, ::osr
    and x, 1
    jmp !x attempt              ; left over from an abandoned order
    out y, 8
    jmp !y over
    irq clear 1
    irq clear 2
    irq clear 3
    set pins, 1
    nop [1]
    mov pins, null
    mov pindirs, ~null
    pull block
    nop [31]
order:
    pull ifempty block
    out pins, 2 [21]
    rise
    nop [2]
    out pins, 2 [21]
    fall
    jmp y-- order
    mov pindirs, null
    pull block
    mov y, osr [19]
    rise
answer:
    nop [21]
    fall
    in pins, 2 [21]
    rise
    in pins, 2
    jmp y-- answer
    pull block
    mov isr, osr
    push block
    nop [16]
    fall
    setr tmr, 0
judge:
    set y, 0
    set x, 1
    wait 1 irq 1 timeout j2
    jmp say
j2:
    set x, 0
    wait 1 irq 2 timeout j3
    jmp say
j3:
    set x, 2
    set y, 1
    wait 1 irq 3 timeout judge
say:
    mov pins, x
    mov pindirs, ~null [21]
    rise
    set x, 3
    mov pins, x [21]
    fall
    mov pindirs, null [31]
    set pins, 0
    set x, 2
    mov isr, x
    push block
    wait 1 irq 5
    jmp y-- attempt
over:
    irq set 0
stop:
    jmp stop
lost:
    set pins, 0
    mov pindirs, null
    set x, 1
    mov isr, x
    push block
    wait 1 irq 5
    jmp attempt
