; SLUICE, judgement. OE register as memory: mask 13..10, kind 9..7, hush 6, gate 5..4, tag 3..0.
; From engine 0: one word per body bit with the last 20 body bits; end word FFFF << 16 | N; then the words of the host:
; openings with the lock in bit 7 (4 bytes), locks | SHUT payload << 4 | locks << 20, flow, openings of gates 3, 2, 1, 0.
.config { out_base=0 out_count=16 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }

.macro nx to                    ; next word; end word -> to
    pull block
    mov x, ::osr
    and x, 1
    jmp x-- \to
.endm
    mov pindirs, null
    set y, 9
h:
    nx dam
    jmp y-- h
    mov pindirs, osr
    out null, 7
    set y, unk
    mov x, osr
    sub x, 1
    jmp !x k1
    sub x, 1
    jmp !x k2
    sub x, 2
    jmp !x k4
    sub x, 3
    jmp !x k7
xl:
    nx fin
    jmp xl
k1:
    set y, look
    jmp once
k7:
    set y, shut
once:
    nx fin
    set y, misfit
    jmp xl
k2:
    set y, 7
k2l:
    nx pe
    jmp y-- k2l
    mov isr, null
    in osr, 8
    set y, nudge
    jmp once
k4:
    set y, 3
k4l:
    nx pe
    jmp y-- k4l
    mov isr, null
    in osr, 4
    mov x, pindirs
    in x, 10
    mov pindirs, isr
    set y, 0
    mov isr, null
    in osr, 4
    mov osr, isr
pc:
    out x, 1
    jmp !x pz
    add y, 8
pz:
    mov x, osr
    jmp x-- pc
    mov isr, null
    jmp y-- fl
    set y, fan0
    jmp once
fl:
    nx pe
    mov x, y
    and x, 7
    jmp x-- fn
    wait 0 irq 3 timeout fn
    in osr, 8
    mov x, osr
    and x, 0xFF
    sub x, 101
    mov x, ::x
    and x, 1
    jmp x-- fn
    irq set 3                   ; amount too large; it stays the last in ISR
fn:
    jmp y-- fl
    set y, fan
    jmp once

pe:
    set y, misfit
fin:
    wait 0 irq 5 timeout dam
    mov x, pindirs
    and x, 0x40
    jmp x-- hush
    mov pc, y
hush:
    irq set 4
stop:
    jmp stop

dam:
    mov pindirs, null
    irq set 5
    set x, 1
    jmp rn
misfit:
    set x, 3
rn:
    out y, 8
    jmp rd
unk:
    mov osr, pindirs
    out null, 7
    out y, 3
    set x, 2
    jmp rd
fan0:
    set y, 0
r4:
    set x, 4
    jmp rd
fan:
    mov y, isr
    and y, 0xFF
    wait 0 irq 3 timeout r4
    pull block
    pull block
    mov x, osr
    out null, 10
    mov y, osr                  ; locks in 13..10
    and y, 0x3C00
    mov osr, x
    mov x, pindirs
    and x, y
    jmp x-- r5
    mov y, isr
    irq set 2
    jmp code0
nudge:
    irq set 1
look:
    mov osr, pindirs
    out null, 4
    out y, 2
    pull block
    jmp sl
sk:
    out null, 8
sl:
    jmp y-- sk
    out y, 7
    wait 1 irq 1 timeout look2
    mov x, isr
    add x, y
    and x, 0xFF
    sub x, 101
    mov x, ::x
    and x, 1
    jmp x-- inr
    mov y, isr
    jmp r4
inr:
    out x, 1
    jmp !x free
    pull block
r5:
    out y, 4
    set x, 5
rd:                             ; X code, Y detail
    irq set 3
    jmp e1
free:
    mov x, isr
    add x, y
    mov isr, y
    in x, 8
    mov y, isr
    jmp code0
shut:
    pull block
    pull block
    out null, 4
    out y, 16
code0:
    set x, 0
e1:                             ; code and tag
    mov isr, x
    mov osr, pindirs
    in osr, 4
    set x, 1
    in x, 1
    in null, 24
    push block
    wait 1 irq 3 timeout n1
    mov isr, y                  ; detail
    in x, 1
    in null, 23
    jmp tail
n1:
    wait 1 irq 1 timeout n2
    pull block                  ; LOOK
    pull block
    mov isr, y
    in osr, 12
    in x, 1
    in null, 11
    jmp tail
n2:
    wait 1 irq 2 timeout n3
    mov osr, pindirs            ; FAN: ISR = 1, mask, then the changed bits; OE = total
    out null, 10
    set x, 1
    mov isr, x
    in osr, 4
    mov pindirs, null
    pull block
ga:
    pull block                  ; old opening
    mov x, isr
    and x, 8
    jmp !x gs
    mov x, osr
    mov osr, y
    out y, 8
    jmp x!=y gc
    jmp gz
gs:
    mov x, osr
    mov osr, y
    mov y, x
gz:
    in null, 1
    jmp gt
gc:
    set x, 1
    in x, 1
gt:
    mov x, pindirs
    add x, y
    mov pindirs, x
    mov y, osr
    mov x, isr
    and x, 0x100
    jmp !x ga
    mov x, pindirs
    in x, 12
    mov y, isr
    set x, 1
n3:
    mov isr, y                  ; 16 bits
    in x, 1
    in null, 15
tail:
    push block
    push block                  ; ISR is 0 now
    jmp stop
look2:
    irq set 1
    jmp code0
