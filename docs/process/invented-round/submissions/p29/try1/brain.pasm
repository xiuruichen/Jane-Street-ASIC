; Carousel head, judgement. CHECK is computed as 37 A + 22 D with A = sum of b(i), D = sum of i * b(i) = n A - C,
; C = sum of all the running values of A.
; Y while receiving: 13..0 C, 25..14 A, 29..26 n.
; OE register as memory (P7 is left out, it is the line): written 7..0 -> bits 15..8, 14..8 -> bits 6..0.
; First 15..12 own head, 3..0 valves; later 15..8 tag, 5..4 class (0 READ, 1 DOSE, 2 unknown kind, 3 silent), 3..0 valves.
; Flags: 4 = bad valve, 5 = five bytes, 6 = seven bytes.
.config { in_base=8 out_base=8 out_count=15 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }

.macro dbl
    mov x, y
    add y, x
.endm
.macro lin                      ; Y = 37 ISR + 22 OSR
    mov y, isr
    dbl
    mov x, osr
    add y, x
    dbl
    dbl
    mov x, isr
    add y, x
    mov x, osr
    add y, x
    dbl
    mov x, osr
    add y, x
    dbl
    mov x, isr
    add y, x
.endm

    pull block
    mov pindirs, osr
    set y, 0
rl:
    pull block
    mov x, ::osr
    and x, 1
    jmp x-- end
    mov x, osr
    add y, x
    out null, 14
    mov x, osr
    and x, 0xFF
    mov isr, x                  ; the byte
    mov osr, y
    out null, 14
    mov x, osr
    and x, 0xFFF
    add y, x
    mov osr, y
    out null, 26
    mov x, osr
    sub x, 1
    jmp !x b0
    sub x, 1
    jmp !x tg
    sub x, 1
    jmp !x va
    jmp rl
b0:
    mov osr, y
    in null, 8
    mov y, isr
    mov x, pindirs
    xor x, y
    mov y, osr
    and x, 0xFF00
    xor x, 0x100
    jmp !x cl
    xor x, 0x300
    jmp !x c1
    xor x, 0x100
    jmp !x c3
    and x, 0xF000
    jmp x-- c3
    set x, 2
    jmp cl
c1:
    set x, 1
    jmp cl
c3:
    set x, 3
cl:
    mov isr, x
    mov x, pindirs
    in x, 4
    in null, 8
    mov pindirs, isr
    jmp rl
tg:
    mov osr, isr
    mov x, pindirs
    mov isr, x
    in osr, 8
    mov pindirs, isr
    jmp rl
va:
    mov osr, y
    mov y, pindirs
    and y, 15
    mov x, isr
    sub x, y
    mov y, osr
    and x, 0x8000
    jmp x-- rl
    irq set 4
    jmp rl

end:
    pull block
    mov x, osr
    sub y, x                    ; the two CHECK bytes taken out
    mov osr, y
    out null, 26
    mov x, osr
    sub x, 5
    jmp x-- n1
    irq set 5
n1:
    sub x, 1
    jmp x-- n2
    irq set 6
n2:
    mov osr, y
    out x, 14
    out y, 12
    mov isr, y
    mov y, ~x
    add y, 1
np:
    mov x, osr
    jmp x-- nq
    jmp nr
nq:
    mov osr, x
    mov x, isr
    add y, x
    jmp np
nr:
    mov osr, y
    irq set 3
li:
    lin
    wait 1 irq 3 timeout li2
    add y, 11001
    pull block                  ; the last four bytes
    mov isr, null
    out x, 8
    in x, 8
    out x, 8
    in x, 8
    mov x, isr
    push block                  ; CHECK received: comes back later
    add x, y
    and x, 0xFFFF
    jmp x-- quiet
    mov x, pindirs
    and x, 0x30
    jmp !x read
    sub x, 0x10
    jmp !x dose
    sub x, 0x10
    jmp !x e1
quiet:
    mov isr, null
    push block
stop:
    jmp stop

read:
    wait 1 irq 5 timeout e4
    out x, 8
    mov y, x
    and y, 0xFC
    jmp y-- e2
    mov isr, x
    pull block
    out null, 16
    mov y, osr
    pull block
    and x, 2
    jmp x-- g2
    mov x, isr
    jmp !x g0
    out null, 16
g0:
    out x, 16
    pull block
    jmp ok
g2:
    pull block
    mov x, isr
    and x, 1
    jmp !x g3
    out null, 16
g3:
    out x, 16
    jmp ok

dose:
    wait 1 irq 6 timeout e4
    wait 0 irq 4 timeout e2
    mov isr, null
    out x, 8
    in x, 8
    in osr, 8
    pull block
    out x, 16
    mov y, isr
    sub x, y
    mov y, ::x
    and y, 1
    jmp y-- e3
    mov y, osr
    pull block
    pull block

ok:                             ; X = value, Y = 16 * head
    mov osr, pindirs
    out null, 8
    mov isr, ~null
    in y, 8
    in osr, 8
    push block
    mov osr, x
    mov isr, ~null
    out x, 8
    in x, 8
    out y, 8
    in y, 8
    push block
    add x, y
    add y, x
    add y, x
    jmp tail

e1:
    set x, 1
    jmp e0
e2:
    set x, 2
    jmp e0
e4:
    set x, 4
e0:
    pull block
    out null, 16
ex:
    mov y, osr
    pull block
    pull block
    add y, x
    mov osr, pindirs
    out null, 8
    mov isr, ~null
    in y, 8
    in osr, 8
    push block
    set y, 0
tail:                           ; X and Y: parts of A and D without the tag and 16 * head
    mov isr, x
    mov osr, pindirs
    out null, 8
    mov x, osr
    add y, x
    mov osr, y
    mov y, isr
    add y, x
    mov isr, y
    jmp li
li2:
    pull block                  ; 37 * 16 * head
    mov x, osr
    add y, x
    pull block                  ; CHECK received
    mov x, osr
    add y, x
    mov osr, ~y
    mov isr, null
    out x, 8
    in x, 8
    out x, 8
    in x, 8
    push block
    jmp stop
e3:
    set x, 3
    jmp ex
