; Larder Link, receiver and judgement (engine 1). DOWN P8.
; Queue: edition, then for each possible PULL all portions (three digits, first lowest, 1 above them) and the edition again.
; OE register as memory: portions still to send << 10 | word in work. The pins of engine 0 are not affected (it has priority).
.config { in_base=8 out_base=0 out_count=16 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }
.macro digit                    ; one step of the check rule for the digit at the OSR's end, Y = a | b << 3 | c << 6
    out x, 3
    mov osr, y
    mov y, x
    add y, x
    add y, x
    add y, 1
    out x, 3
    mov isr, x
    out x, 3
    add y, x
    and y, 7
    mov x, osr
    xor x, y
    mov osr, isr
    mov isr, x
    in y, 3
    mov y, osr
    add x, y
    and x, 7
    mov y, isr
    mov isr, x
    in y, 6
    mov y, isr
.endm
    mov pindirs, null
drain:
    pull block
    mov x, osr
    and x, 0x200
    jmp x-- drain
    mov x, osr                  ; edition
    mov isr, null
    wait 1 pin 0
hi:
    set y, 0
    setr tmr, 24
    wait 1 edge 0 timeout h1
    jmp lo
h1:
    set y, 3
    setr tmr, 13
    wait 1 edge 0 timeout h2
    jmp lo
h2:
    set y, 6
    setr tmr, 18
    wait 1 edge 0 timeout tail
lo:
    setr tmr, 27
    wait 1 edge 0 timeout l1
    jmp dg
l1:
    add y, 1
    setr tmr, 13
    wait 1 edge 0 timeout l2
    jmp dg
l2:
    add y, 1
    wait 1 edge 0
dg:
    in y, 3
    jmp hi
tail:
    mov osr, isr
    out null, 9
    out y, 9
    xor x, y
    mov isr, x
    mov x, osr
    wait 0 pin 0
    jmp !x pull
    sub x, 5
    jmp !x keep
    irq set 1                   ; HELD
    mov isr, y
    push block
stop:
    jmp stop
keep:
    irq set 2
    mov osr, isr
    set x, 11
    mov isr, x
    push block                  ; digit 3
    set x, 1
    mov isr, x
    in osr, 3
    out null, 3
    in osr, 3
    out null, 3
    in osr, 3
    mov pindirs, isr
    mov y, isr
    push block                  ; seal
    set y, 28
    jmp tri
pull:
    mov osr, y
    out y, 3
    mov isr, y
    set x, 1
    in x, 1
    out x, 3
    in y, 3
    in x, 3
    out null, 2
    in null, 1
    in osr, 1
    in null, 1                  ; digits 2, offset, count
    mov pindirs, isr
    mov y, isr
    and y, 0x3FF
    mov isr, y
    push block
    jmp sk
sj:
    pull block
sk:
    jmp x-- sj
    set y, 5|2<<3|7<<6
tri:
    mov osr, pindirs
    digit
    mov osr, pindirs
    out null, 3
    digit
    mov osr, pindirs
    out null, 6
    digit
    mov osr, pindirs
    out null, 10
    mov x, osr
    jmp !x fin
    sub x, 1
    pull block
    mov isr, osr
    push block
    mov isr, x
    in osr, 10
    mov pindirs, isr
    jmp tri
fin:
    or y, 0x200
    mov isr, y
    push block
    push block                  ; 0
    jmp drain
