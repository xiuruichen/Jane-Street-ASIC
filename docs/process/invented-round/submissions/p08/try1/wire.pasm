; PARLEY, wire engine (E0). LINE P0, GATE P13. 1 tick = 2 ticks of the sheet.
; Queue: ASK bits (host), then from E1: received bits (for the log), VERDICT bits or 0, soft or 16 (no pulse).
; Bit words: first bit lowest, a 1 above the last bit. To E1: each received bit as a word.
; The interval length before is the place in the program. Flag 1: the message sent is the VERDICT. Flag 0: over.
.config { in_base=0 out_base=0 out_count=1 set_base=13 set_count=1 autopush=true push_thresh=1 pull_thresh=32 in_shift_right=false out_shift_right=true }
.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
.macro next zero                ; falls through for a 1
    mov x, osr
    sub x, 1
    jmp !x sent
    out x, 1
    jmp !x \zero
.endm
    mov pins, null
    mov pindirs, null
    set pins, 0
    set pindirs, 1
    pull block
send:
    mov pins, ~null
    mov pindirs, ~null
    setr tmr, 117
    tw
    mov pins, null
sl:
    next ts
    jmp tm
ts:
    setr tmr, 22
    tw
    mov pins, ~pins
    next tm
    jmp tl
tm:
    setr tmr, 42
    tw
    mov pins, ~pins
    next tl
    jmp ts
tl:
    setr tmr, 62
    tw
    mov pins, ~pins
    jmp sl
sent:
    nop [15]
    mov pindirs, null
    wait 0 irq 1 timeout gate
    set x, 1
    wait 1 pin 0
    wait 0 pin 0
rl:
    setr tmr, 37                ; S or M
    wait 1 edge 0 timeout rl1
    in null, 1
    jmp rs
rl1:
    setr tmr, 45
    wait 1 edge 0 timeout heard
    in x, 1
rm:
    setr tmr, 47                ; S or L
    wait 1 edge 0 timeout rm1
    in x, 1
    jmp rs
rm1:
    setr tmr, 35
    wait 1 edge 0 timeout heard
    in null, 1
    jmp rl
rs:
    setr tmr, 57                ; M or L
    wait 1 edge 0 timeout rs1
    in null, 1
    jmp rm
rs1:
    setr tmr, 25
    wait 1 edge 0 timeout heard
    in x, 1
    jmp rl
heard:
    pull block
    pull block
    mov x, osr
    jmp !x over
    irq set 1
    nop [31]
    nop [15]
    jmp send
gate:
    pull block
    mov y, osr
    mov x, y
    sub x, 16
    jmp !x over
    nop [31]
    nop [31]
    nop [31]
    nop [22]
    set pins, 1 [31]
    nop [31]
    nop [31]
    nop [22]
soft:
    jmp !y fall
    sub y, 1
    nop [16]
    jmp soft
fall:
    set pins, 0
over:
    irq set 0
stop:
    jmp stop
