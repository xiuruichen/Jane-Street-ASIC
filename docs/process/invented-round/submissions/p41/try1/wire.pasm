; HAGGLE: the steps. P0 GOT, P1-P3 LA LB LC (open drain), P13 OPEN, P14 STEP, P15 DEAL.
; Queue: ASK, four words that go on to engine 1 when the QUOTE is nearly in, then what engine 1 sends:
; a command (0 pass, 1 deal) and a message.
; Message: dibits, lowest first; what is left at the end tells what follows: 1 QUOTE or SHUT, 2 SLIP, 3 nothing.
.config { in_base=0 out_base=0 out_count=16 in_shift_right=true out_shift_right=true }

.macro step d                   ; next STEP edge, then GOT
    mov x, pins [\d]
    and x, 0xE000
    xor x, 0x4000
    mov pins, x
    wait 1 edge 0
.endm

    mov pins, null
    set x, 0xE000
    mov pindirs, x
    mov osr, null
    pull block
    set x, 0x2000
    mov pins, x [25]            ; OPEN
talk:
    set x, 0xE00C
    mov pindirs, x
    step 20
tl:
    mov x, osr
    sub x, 1
    set y, 11
    jmp !x tail
    sub x, 1
    set y, 100
    jmp !x tail
    sub x, 1
    set y, 0
    jmp !x tail
    out x, 2
    set y, 0xE002
    jmp !x g
    set y, 0xE004
    sub x, 1
    jmp !x g
    set y, 0xE008
    sub x, 1
    jmp !x g
    set y, 0xE006
g:
    mov pindirs, y
    step 20
    jmp tl
tail:
    set x, 0xE00A
    mov pindirs, x
    step 20
    jmp !y close
    set x, 0xE000               ; let go and listen
    mov pindirs, x
ll:
    step 18
    mov x, pins
    and x, 14
    mov isr, x
    push block
    xor x, 4
    jmp !x lt
    jmp y-- ll
    set y, 3
fw:
    pull block
    mov isr, osr
    push block
    jmp y-- fw
    set y, 100
    jmp ll
lt:
    xor y, 100
    jmp y-- close               ; a SHUT (3 left) or a SLIP: only after a QUOTE 100 are left
    pull block
    mov x, osr
    jmp !x ho
    mov x, pins
    and x, 0xE000
    or x, 0x8000
    mov pins, x                 ; DEAL
ho:
    step 16
    pull block
    jmp talk
close:
    nop [18]
    mov pins, null
    set x, 0xE000
    mov pindirs, x
    irq set 0
stop:
    jmp stop
