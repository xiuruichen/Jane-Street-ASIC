; PINCER, the whole device in one engine. TELL P0, BEAT P1, ORD P13, CALL P14. 1 tick = 2 ticks of the sheet.
; Queue for each try: start value of Y; the order as 2 * 20 bits in the sequence of the half beats;
; 32 masks, one per half beat of the answer; floor | last try << 16.
; Y is the XOR of the masks of all ones: bits 13..0 are zero if the answer is usable, 15..14 verdict, 31..16 value.
; Log: Y of each try, all ones for silence.
.config { in_base=0 jmp_pin=0 out_base=13 out_count=1 set_base=13 set_count=2 push_thresh=32 pull_thresh=20 in_shift_right=true out_shift_right=true }
.macro half
    pull block [10]
    in pins, 1
    jmp !pin \@z
    mov x, osr
    xor y, x
\@z:
.endm
.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
    set pins, 0
    set pindirs, 3
try:
    pull block
    mov y, osr
    mov isr, null
    set pins, 2
    pull block
    set x, 19
order:
    pull ifempty block
    wait 1 pin 1
    out pins, 1
    wait 0 pin 1
    out pins, 1
    jmp x-- order
    setr tmr, 1100
    nop [31]
    nop [8]
    set pins, 2
    wait 1 pin 1 timeout silent
    jmp first
beat:
    wait 1 pin 1
first:
    half
    wait 0 pin 1
    half
    jmp isrf judge
    jmp beat
judge:
    setr tmr, 78
    mov isr, y
    push block
    mov osr, y
    out x, 14
    jmp x-- bad
    out x, 2
    jmp !x taken
    sub x, 1
    jmp !x busy
    sub x, 1
    jmp !x bad
    tw                          ; NEVER
    set pins, 0
    jmp over
taken:
    out x, 16
    pull block
    out y, 16
    sub x, y
    mov x, ::x
    and x, 1
    jmp x-- drop
    set y, 0
    set x, 0
    jmp pulse
silent:
    setr tmr, 90
    mov isr, ~null
    push block
    set x, 31
drain:
    pull block
    jmp x-- drain
bad:
    set x, 3
    jmp again
busy:
    out x, 16
    add x, 3
again:                          ; X: pause in units of 200 ticks of the sheet
    pull block
    out null, 16
    out y, 1
    jmp y-- drop
    set y, 1
    jmp pulse
drop:
    set y, 2
    set x, 0
pulse:                          ; Y + 1 times 120 ticks of the sheet
    tw
    set pins, 3
long:
    nop [29]
    nop [28]
    jmp y-- long
    set pins, 2 [29]
    set pins, 0
    jmp !x over
pause:
    nop [31]
    nop [31]
    sub x, 1 [31]
    jmp !x try
    jmp pause [2]
over:
    irq set 0
stop:
    jmp stop
