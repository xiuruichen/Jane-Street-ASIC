; HAGGLE: the decision. Gets the lane levels (times 2) of each received symbol.
; ISR: the QUOTE: 1..0 kind, 13..2 offer, 17..14 grade, 21..18 parity.
.config { push_thresh=22 in_shift_right=true out_shift_right=true }

.macro get                      ; next dibit into X
    pull block
    out null, 1
    mov x, osr
    set y, 6
    sub y, x
    mov osr, y
    out null, 1
    mov x, osr
    xor x, y
.endm
.macro amount                   ; X = 0 if the offer is good
    mov y, osr
    mov x, isr
    and x, 0x3FFC
    sub x, y
    and x, 0x8000
.endm

    mov isr, null
    pull block                  ; HEAD
    get
    in x, 2
    xor x, 2
    jmp !x stop                 ; SHUT
ql:
    get
    in x, 2
    jmp isrf qe
    jmp ql
qe:
    in null, 10
    mov osr, isr
    out null, 14
    out y, 4
    pull block                  ; 3..0 lowest grade, 29..18 least
    mov x, osr
    and x, 15
    out null, 16
    sub y, x
    and y, 0x8000
    jmp !y gg
    amount
    jmp !x r2
    set y, 3|3<<2|2<<4|1<<6|3<<8
    jmp pass
r2:
    set y, 3|2<<2|2<<4|0<<6|3<<8
    jmp pass
gg:
    amount
    jmp !x deal
    set y, 3|1<<2|3<<4|3<<6|3<<8
pass:
    mov isr, null
    push block
    mov isr, y
    push block
stop:
    jmp stop
deal:
    mov osr, isr                ; keep the QUOTE
    set x, 1
    mov isr, x
    push block
    mov isr, osr
    pull block                  ; TAKE for the whole amount wanted
    mov x, osr
    and x, 0x3FFC
    mov y, isr
    and y, 0x3FFC
    sub y, x
    and y, 0x8000
    jmp y-- part
    mov isr, osr
    jmp last
part:
    mov osr, isr
    out null, 14
    out x, 4
    mov y, x
    and y, 8
    pull block                  ; parity changes for the grades 0 to 7
    jmp !y pt
    pull block                  ; 8 to 15
pt:
    and x, 7
ps:
    jmp x-- pn
    jmp pd
pn:
    out null, 4
    jmp ps
pd:
    out y, 4
    mov osr, isr
    out null, 18
    mov x, osr
    xor y, x
    mov x, isr
    and x, 0x3FFC
    or x, 2
    mov isr, null
    in x, 14
    in y, 4
    set x, 2
    in x, 2
    in null, 12
last:
    push block
    jmp stop
