; Triptych head: the check values. Listens to ASK and to the own reply on SAY, then sends the check and CLOSE.
; OSR = P (used up digit by digit), ISR = P xor digits.
; OE register = Q in bits 7..0. It is written rotated by 5 places (out_base) and read back as it is;
; engine 0 always drives the wired pins, so these bits never show.
; Y: 2..0 SAY levels, 5..3 ASK levels, 7..6 JOINs seen
.config { in_base=5 out_base=5 out_count=16 push_thresh=8 pull_thresh=16 in_shift_right=true out_shift_right=true }
.define PACE 30

    mov y, pins
    and y, 0x3F
l:
    mov x, pins
    xor x, y
    and x, 0x3F
    jmp !x l
    mov x, pins
    xor x, y
    and x, 0x3F
    xor y, x
    add x, tb
    mov pc, x
tb:
    jmp l
; 1: OPEN of the own reply: go on from the request's P and Q
    and y, 0x3F
    mov x, pindirs
    in x, 16
    in x, 16
    in null, 2
    mov pindirs, isr
    jmp so
; 8: OPEN on ASK
op:
    set x, 0x5A
    mov osr, x
    set x, 0x1806              ; 0xC3
    mov pindirs, x
    mov isr, null
    and y, 0x3F
    jmp l
    nop
; 16: JOIN
    add y, 0x40
    mov x, y
    and x, 0x80
    jmp !x l
    jmp j2
u0:
    xor y, 3
    jmp em
    nop
; 24: digit 0
    out x, 2
    in x, 2
    jmp dn
u1:
    xor y, 6
    jmp em
    nop
    nop
    nop
; 32: CLOSE
    jmp l
u2:
    xor y, 5
    jmp em
    nop
    nop
    nop
    nop
    nop
; 40: digit 2
    out x, 2
    xor x, 2
    in x, 2
    jmp dn
v0:
    out x, 2
    in x, 2
    jmp dv
    nop
; 48: digit 1
    out x, 2
    xor x, 1
    in x, 2
    jmp dn
v1:
    out x, 2
    xor x, 1
    in x, 2
    jmp dv
; 56: digit 3
    out x, 2
    xor x, 3
    in x, 2
dn:
    jmp isrf be
    jmp l
be:
    in null, 24
    mov x, isr
    in x, 8
    in x, 8
    in null, 21
    mov x, isr
    mov osr, x                  ; new P
    mov isr, y
    mov y, pindirs
    add x, y
    mov y, isr
    in x, 8
    in x, 8
    in x, 8
    in null, 12
    mov pindirs, isr            ; new Q
    mov isr, null
    jmp l
j2:
    in osr, 8
    mov x, pindirs
    in x, 8
    in null, 16
    mov osr, isr
    mov pindirs, isr
    mov isr, null
m:                              ; the check digits: xor with P, Q has to give 0
    mov x, pins
    xor x, y
    and x, 0x3F
    jmp !x m
    mov x, pins
    xor x, y
    and x, 0x3F
    xor y, x
    add x, mb-8
    mov pc, x
mb:
; OPEN
    jmp op
v2:
    out x, 2
    xor x, 2
    in x, 2
    jmp dv
    nop
    nop
    nop
; JOIN
    jmp m
v3:
    out x, 2
    xor x, 3
    in x, 2
dv:
    jmp isrf bf
    jmp n
    nop
    nop
; digit 0
    out x, 2
    in x, 2
    jmp m
cl:
    xor y, 4
    wait 1 irq 7 timeout c2
c2:
    mov pins, y
    irq set 2
stop:
    jmp stop
; CLOSE
    mov x, isr
    jmp x-- l
    irq set 0
    jmp l
    nop
    nop
    nop
    nop
; digit 2
    out x, 2
    xor x, 2
    in x, 2
    jmp m
    nop
    nop
    nop
    nop
; digit 1
    out x, 2
    xor x, 1
    in x, 2
    jmp m
    nop
    nop
    nop
    nop
; digit 3
    out x, 2
    xor x, 3
    in x, 2
    jmp m
    nop
    nop
    nop
    nop
bf:
    in null, 24
    mov x, isr
    in x, 8
    in x, 8
    in null, 21
    mov x, isr
    mov osr, x                  ; new P
    mov isr, y
    mov y, pindirs
    add x, y
    mov y, isr
    in x, 8
    in x, 8
    in x, 8
    in null, 12
    mov pindirs, isr            ; new Q
    mov isr, null
    jmp n
so:
    in null, 3
    mov osr, isr
    mov isr, null
n:                              ; the own reply: no skew, so one look is enough
    mov x, pins
    xor x, y
    and x, 7
    jmp !x n
    xor y, x
    add x, nt-2
    mov pc, x
nt:
    jmp sj
    jmp v0
    jmp n
    jmp v2
    jmp v1
    jmp v3
sj:
    add y, 0x40
    mov x, y
    and x, 0x80
    jmp !x n
    setr tmr, 15
    in osr, 8
    mov x, pindirs
    in x, 8
    in null, 16
    mov osr, isr
    set x, 7
    mov pindirs, x              ; engine 0 still wins these pins
di:
    out x, 2
    add x, tt
    mov pc, x
tt:
    jmp u0
    jmp u1
    jmp u2
    xor y, 7
em:
    wait 1 irq 7 timeout e2
e2:
    irq set 3                   ; the first time this hands the wires over
    mov pins, y
    setr tmr, PACE-1
    jmp osre cl
    jmp di
