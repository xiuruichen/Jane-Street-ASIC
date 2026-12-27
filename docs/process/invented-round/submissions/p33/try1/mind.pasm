; TURNSTILE, judging and answering engine (E1). DA P0, DB P1 pulled low by OE, STEP P2, TOOK P14 (read).
; Queue: codes from E0, and after the body of the request: own number; LEVEL reply; top speed (-2 if held);
; DENY reply for that; stock; 0; all ones. Replies without check, a one above the last bit.
.config { in_base=0 out_base=0 out_count=16 set_base=0 set_count=2 push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro shift                      ; Y: bit 11 already changed by the message bit
    mov x, y
    add y, x
    mov x, y
    and x, 0x1000
    jmp !x \@n
    xor y, 0x14B7
\@n:
.endm
.macro take                     ; bits until ISR has counted 32
\@l:
    pull block
    mov x, osr
    and x, 2
    jmp x-- bad
    out x, 1
    in x, 1
    jmp !x \@z
    xor y, 0x800
\@z:
    shift
    jmp isrf \@e
    jmp \@l
\@e:
.endm
.macro next
    pull block
    mov x, osr
.endm
.macro neg to
    mov x, ::x
    and x, 1
    jmp x-- \to
.endm
    mov pindirs, null
    mov pins, null
    set y, 0x9D2
    mov isr, null
    in null, 24
    take
    mov osr, isr
    out null, 28
    mov x, osr
    sub x, 3
    jmp !x short
    sub x, 2
    jmp !x dose
    sub x, 5
    jmp !x hold
    sub x, 2
    jmp !x free
badnext:
    pull block
bad:
    mov x, osr
    sub x, 3
    jmp x-- badnext
silent:
    wait 0 pin 2
    jmp over
short:
    in null, 24
    jmp judge
dose:
    mov osr, isr
    out null, 24
    mov isr, null
    in osr, 8
    take
judge:                          ; ISR: number, verb, volume, speed
    irq set 1
    mov x, y                    ; Y = check value * 2 + 1, kept in OE bits 14..2
    add y, x
    add y, 1
    mov x, y
    add y, x
    mov x, y
    add y, x
    mov pindirs, y
    next
    mov y, x
    mov osr, isr
    out x, 4
    jmp x!=y none
    out x, 4
    sub x, 3
    jmp !x level
    out x, 16
    out y, 8
    mov isr, x
    next
    next
    sub x, y
    neg fast
    next
    next
    mov y, isr
    sub x, y
    mov y, x
    neg much
    mov isr, null
    set x, 9
    in x, 4
    in y, 16
    set x, 1
    in x, 12
    jmp rest
much:
    set x, 0x13E
    mov isr, x
    jmp rest
fast:
level:
    pull block
    mov isr, osr
    jmp rest
hold:
    mov isr, null
    in null, 24
    take
free:
    irq set 1
    mov x, y
    add y, x
    add y, 1
    mov isr, null
    set x, 0
drop:
    pull block
    mov x, ~osr
    jmp x-- drop
    jmp check
none:
    mov isr, null
rest:
    pull block
    mov x, ~osr
    jmp x-- rest
    mov osr, pindirs
    out null, 2
    out y, 13
    mov pindirs, null
check:                          ; bit 12 of Y is the next check bit, 0x1000 the end
    mov x, y
    and x, 0x1FFF
    sub x, 0x1000
    jmp !x fin
    pull block
    mov x, osr
    and x, 2
    jmp x-- bad
    mov x, y
    and x, 0x1000
    jmp !x e0
    out x, 1
    jmp !x badnext
    jmp good
e0:
    out x, 1
    jmp x-- badnext
good:
    mov x, y
    add y, x
    jmp check
fin:
    pull block
    mov x, osr
    sub x, 3
    jmp x-- badnext
    mov x, isr
    jmp !x silent
    mov osr, y
    out null, 13
    out y, 12
    mov osr, isr
    wait 0 pin 2
    nop [28]
    set pindirs, 3
send:
    wait 1 pin 2
    mov x, osr
    jmp !x sendchk
    out x, 1
    in x, 1
    jmp !x s0
    xor y, 0x800
s0:
    shift
    mov x, osr
    sub x, 1
    jmp x-- turn
    mov osr, null
    mov x, y
    add y, x
    add y, 1
    jmp turn
sendchk:
    mov x, y
    and x, 0x1FFF
    sub x, 0x1000
    jmp !x stopstep
    mov x, y
    and x, 0x1000
    jmp !x c0
    set x, 1
c0:
    in x, 1
    mov x, y
    add y, x
turn:                           ; OE: A 1, B 2, C 3
    mov x, ::isr
    and x, 1
    jmp !x back
    mov x, pindirs
    sub x, 3
    jmp !x wrap
    add x, 4
    jmp put
wrap:
    set x, 1
    jmp put
back:
    mov x, pindirs
    sub x, 1
    jmp x-- dec
    set x, 3
    jmp put
dec:
    add x, 1
put:
    mov pindirs, x
    wait 0 pin 2
    jmp send
stopstep:
    mov pindirs, null
    wait 0 pin 2
over:
    wait 0 gpio 14
    irq set 0
stop:
    jmp stop
