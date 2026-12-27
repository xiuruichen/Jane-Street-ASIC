; QUARTERDECK, clock and request (E0). PA P8, PB P9, HAIL P10, RDY P13, BEAT P14. 1 tick = 2 ticks of the sheet.
; To E1: header << 26, then AMOUNT << 20 or byte pairs << 16, then (not for NOTE) 15 words from the host.
; OE bit 4: ASK. Y: position before.
.config { in_base=8 out_base=0 out_count=16 set_base=13 set_count=2 push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
.macro field n                  ; n quarters to the top of ISR and to E1; ends with TMR running for the low
    mov isr, null
    in null, 32-2*\n
\@l:
    tw
    set pins, 2
    setr tmr, 28
    tw
    set pins, 0
    setr tmr, 38
    mov x, pins
    and x, 3
    mov osr, x
    and x, 2
    jmp !x \@k
    mov x, osr
    xor x, 1
    jmp \@j
\@k:
    mov x, osr
\@j:
    sub x, y
    in x, 2
    add y, x
    and y, 3
    jmp isrf \@e
    jmp \@l
\@e:
    mov osr, isr
    push block
.endm
    set pins, 0
    set x, 0x6000
    mov pindirs, x
    pull block
    set y, 0
    set pins, 1
    wait 1 pin 2
    set pins, 0
    setr tmr, 110
    field 3
    out null, 26
    out x, 2
    out null, 2
    jmp !x ask
    sub x, 1
    jmp !x probe
    sub x, 1
    jmp !x note
    jmp amount
ask:
    set x, 0x6010
    mov pindirs, x
amount:
    field 6
    set y, 6
    mov x, pindirs
    and x, 0x10
    jmp !x answer
    set y, 12
answer:                         ; Y + 1 pulses
    wait 0 pin 2
    setr tmr, 210
    set x, 14
hand:
    pull block
    mov isr, osr
    push block
    jmp x-- hand
    mov x, y
    tw
pulse:
    set pins, 2 [29]
    set pins, 0 [31]
    nop [15]
    jmp x-- pulse
stop:
    jmp stop
probe:
    out x, 2
    set y, 6
p1:
    jmp !x answer
    add y, 6
    sub x, 1
    jmp p1
note:
    out x, 2
    jmp !x n0
    sub x, 1
    jmp !x n1
    sub x, 1
    jmp !x n2
    field 8
n2:
    field 8
n1:
    field 8
n0:
    field 8
    wait 0 pin 2
    irq set 0
    jmp stop
