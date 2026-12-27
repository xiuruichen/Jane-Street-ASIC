; TURNSTILE, handshake engine (E0). DA P0, DB P1, STEP P2, TOOK P14, RDY P15. 1 tick = 2 ticks of the sheet.
; It acknowledges every step and tells E1 what the step carried: bit 0 or 1, 2 same symbol again, 3 open.
; Y: symbol before (DA + 2 DB: C 0, B 1, A 2). Forward is one less, modulo 3.
; Queue: 0, then 7 words for E1, given when flag 1 is set, before the next step's code.
.config { in_base=0 set_base=14 set_count=2 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }
    set pins, 0
    set pindirs, 3
    pull block
    set y, 0
    set pins, 2
    wait 0 pin 0
    set pins, 0
step:
    wait 1 pin 2
    wait 1 irq 1 timeout look
    setr tmr, 40
    set x, 6
hand:
    pull block
    mov isr, osr
    push block
    jmp x-- hand
    jmp code
look:
    setr tmr, 42
code:
    mov isr, null
    in pins, 2
    mov x, isr
    sub x, 3
    jmp !x open
    add x, 3
    sub x, y
    mov y, isr
    jmp !x same
    sub x, 1
    jmp !x zero
    add x, 3
    jmp !x zero
    set x, 1
    jmp tell
same:
    set x, 2
    jmp tell
open:
    set x, 3
    jmp tell
zero:
    set x, 0
tell:
    mov isr, x
    push block
    wait 1 irq 7 timeout took
took:
    set pins, 1
    wait 0 pin 2
    nop [24]
    set pins, 0
    jmp step
