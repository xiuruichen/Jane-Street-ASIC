; TALLYRUN, listening engine (E0). LINE P0 (only read here), RDY P13. 1 tick = 2 ticks of the sheet.
; Queue (host): 0, then 18 words for E1, which it gets when the request is over.
; To E1 per run: digit; 4 overlong low run; 12 LINE high for 300 ticks. Flag 1 from E1: the reply begins.
.config { in_base=0 set_base=13 set_count=1 push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro part lev, n, d, to       ; ends within n: digit d
    setr tmr, \n
    wait \lev pin 0 timeout \@n
    set x, \d
    jmp \to
\@n:
.endm
    set pins, 0
    set pindirs, 1
    pull block
    set pins, 1
    wait 0 pin 0
    set pins, 0
    nop [31]
    wait 1 pin 0
    nop [4]
high:
    part 0, 32, 0, hd
    part 0, 18, 1, hd
    part 0, 18, 2, hd
    part 0, 65, 3, hd
    set x, 12
    mov isr, x
    push block
hand:
    set x, 17
h1:
    pull block
    mov isr, osr
    push block
    jmp x-- h1
stop:
    jmp stop
hd:
    setr tmr, 0
    wait 0 irq 1 timeout hand
    mov isr, x
    push block
    part 1, 30, 0, ld
    part 1, 18, 1, ld
    part 1, 18, 2, ld
    part 1, 31, 3, ld
    set x, 4
    wait 1 pin 0
ld:
    mov isr, x
    push block
    jmp high
