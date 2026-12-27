; Triptych head: layout of the request, judgement, reply up to its second JOIN.
; P5-P7 SAY, P8-P10 ASK, P4 RDY. The OE bits of P0-P3 (no wires) keep the own head number.
; Y while listening: 2..0 ASK levels, 11..3 phase and digits left, 21..12 damaged, 31..22 foreign.
.config { in_base=8 out_base=8 out_count=16 set_base=4 set_count=1
          push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.define QUIET 100
.define PACE 30


    mov pins, pins
    pull block
    mov pindirs, osr
    mov y, pins
    and y, 7
    set pins, 1
l:
    mov x, pins
    xor x, y
    and x, 7
    jmp x-- g
    jmp tmr_z to
    jmp l
g:
    setr tmr, QUIET
    mov x, pins
    xor x, y
    and x, 7
    xor y, x
    add x, tb
    mov pc, x
tb:
    jmp l
    jmp op
    jmp join
    jmp d0
    jmp close
    jmp d2
    jmp d1
    set x, 3
dig:
    in x, 2
    sub y, 8
    jmp isrf full
    jmp l
d0:
    set x, 0
    jmp dig
d1:
    set x, 1
    jmp dig
d2:
    set x, 2
    jmp dig
full:
    jmp osre first
psh:
    push block
    jmp l
first:
    mov osr, isr                ; the first four bytes stay here
    jmp psh
op:
    set pins, 0
    irq clear 0
    mov isr, null
    jmp o2
join:
    mov x, y
    and x, 0xFF8
    xor x, 0x200
    jmp !x j1
    xor x, 0x600
    jmp !x j2
bad:
    or y, 0x800                 ; stays wrong until the silence
    jmp l
to:                             ; silence
    mov x, y
    and x, 0xFF8
    jmp !x l                    ; between two messages
    sub y, x
    add y, 0x1000
    jmp l
j1:
    mov osr, isr
    out null, 23
    mov x, osr
    and x, 0x1E0                ; 4 digits per payload byte
    add y, x
    sub y, 0x40
o2:
    out null, 32                ; OSR counts as empty
j2:
    add y, 0x240                ; next phase, 8 digits
    jmp l
close:
    mov x, y
    and x, 0xFF8
    xor x, 0x600
    jmp x-- bad
    push block
    mov isr, osr
    push block
    wait 1 irq 0 timeout to     ; wrong check
    mov isr, y
    mov y, pindirs
    mov x, osr
    and x, 15
    or x, 0xF0
    jmp x!=y other
    push block
    mov isr, osr
    out null, 4
    out x, 4
    out null, 4
    out y, 4                    ; count; OSR = first two payload bytes
    jmp x-- k1
ref1:
    set y, 1
    jmp ref
other:
    xor x, 0xFF
    jmp !x all
    mov y, isr
    sub y, 0x600
    set x, 0x200
    mov x, ::x
    add y, x                    ; foreign + 1
    jmp l
all:
    push block
    irq set 2
stop:
    jmp stop
k1:
    jmp x-- k2
    jmp y-- ref1
    set x, 4
    set y, 16<<8|c1
    jmp hdr
k5:
    jmp x-- ref1
    jmp y-- ref1
    set x, 2
    set y, 8<<8|c1
    jmp hdr
k2:
    jmp x-- k3
    xor y, 3
    jmp y-- ref1
    mov y, ~osr
    pull block                  ; low
    mov x, osr
    add y, x                    ; low - 1 - target
    pull block                  ; high - low + 1
    mov x, osr
    add x, y
    mov x, ~x
    and x, y
    mov x, ::x
    and x, 1
    jmp !x ref2
    set x, 2
    set y, c2
    jmp hdr
k3:
    jmp x-- k4
    sub y, 2
    mov x, y
    and x, 0xFFF8
    jmp x-- ref1
    out x, 8
    add x, y
    and x, 0xFFF0
    jmp x-- ref3
    set x, 1
    set y, 4<<8|c3
    jmp h2
k4:
    jmp x-- k5
    xor y, 2
    jmp y-- ref1
    out x, 8
    mov y, osr
    sub y, 1
    add x, y
    and x, 0xFFF0
    and y, 0xFFF8
    or x, y
    jmp x-- ref3
    mov x, osr
    set y, c4
h2:
    pull block
    pull block
hdr:                            ; X = count, Y = what follows the header, ISR = first four bytes
    mov osr, isr
    in osr, 12
    in x, 4
    mov x, pins
    xor x, 0x2000
    mov pins, x                 ; OPEN
    setr tmr, PACE
    in null, 16
    out null, 16
    mov x, osr
    mov osr, isr
    in y, 16
    in x, 16
    set y, 8
dl:                             ; sends Y digits, then goes on at ISR
    jmp y-- more
    mov osr, isr
    out x, 8
    out y, 8                    ; digits of the next part
    mov pc, x
more:
    pull ifempty block
    out x, 2
    jmp x-- t1
    mov x, pins
    xor x, 0x6000
    jmp em
t1:
    jmp x-- t2
    mov x, pins
    xor x, 0xC000
    jmp em
t2:
    jmp x-- t3
    mov x, pins
    xor x, 0xA000
    jmp em
t3:
    mov x, pins
    xor x, 0xE000
em:
    wait 1 irq 7 timeout e2
e2:
    mov pins, x
    setr tmr, PACE
    jmp dl
ref3:
    set y, 3
    jmp ref
ref2:
    set y, 2
ref:                            ; Y = reason
    mov osr, isr
    in osr, 4
    set x, 14
    in x, 4
    out null, 8
    in osr, 8
    in y, 16
    set x, 1
    set y, 4<<8|jt
    jmp hdr
c1:
    set x, 6
sk:
    pull block
    jmp x-- sk
    jmp jt
c2:
    mov y, osr
    set x, 4
sm:
    pull block
    jmp x-- sm
    mov x, osr
    and x, 0xFFFF
    sub x, y
    mov y, ::x
    and y, 1
    jmp !y pl
    mov x, ~x
    add x, 1
pl:
    mov osr, x
    set y, 8
    jmp jt
c4:
    out null, 6
    mov y, osr                  ; four digits per byte
c3:
    mov osr, isr
    out null, 18
    out x, 2
n1:
    pull block
    jmp x-- n1
    mov x, ::isr
    and x, 0x8000
    jmp !x na
    out null, 8
na:
    mov x, ::isr
    and x, 0x4000
    jmp !x jt
    out null, 16
jt:
    set x, cc
jo:
    mov isr, x
    mov x, pins
    xor x, 0x4000               ; JOIN
    jmp em
cc:
    set x, cd
    jmp jo
cd:
    set x, 0x1000
    wait 1 irq 3                ; the other engine takes the wires now
    mov pindirs, x
    jmp stop
