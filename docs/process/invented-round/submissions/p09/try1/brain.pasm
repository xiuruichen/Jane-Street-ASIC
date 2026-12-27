; Cellarwalk, deciding engine (E1). Queue from E0: wires (HEEL, XA, XB) per message stride, then two words per well from the host:
; free + 1 (0: sealed) | stock << 16 | warmth << 24, and reply to a DRAW not granted in full (20 bits) | reply to GAUGE << 20.
; Replies as digits, first digit in the low bits. OE register: old position, bits 15..4 strides to come; later number of digits.
.config { out_base=0 out_count=16 push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro get                      ; next digit into ISR, position in Y
    pull block
    mov x, osr
    and x, 6
    add x, \@t
    mov pc, x
\@t:
    set x, 0
    jmp \@g
    set x, 1
    jmp \@g
    set x, 3
    jmp \@g
    set x, 2
\@g:
    mov osr, x
    mov x, pindirs
    and x, 3
    mov y, x
    mov x, osr
    sub x, y
    sub x, 1
    and x, 3
    in x, 2
    mov x, pindirs
    sub x, y
    mov y, osr
    or x, y
    mov pindirs, x
.endm
    mov pindirs, null
    mov isr, null
    get
    jmp !y balk
    irq set 1
    get
    mov osr, isr                ; second digit << 30 | kind << 28
    out null, 28
    out x, 2
    jmp !x gauge
    sub x, 1
    jmp !x draw
    out x, 2                    ; STAMP: 4 * (c + 1) more
    add x, 1
    mov isr, null
    mov osr, null
    irq set 5
    jmp more
draw:
    set x, 1
more:                           ; X = bytes to come
    mov osr, x
    mov x, pindirs
    and x, 3
    mov y, x
    mov x, osr
bytes:
    add y, 0x40
    sub x, 1
    jmp !x begin
    jmp bytes
begin:
    mov pindirs, y
loop:
    irq set 1
    get
    mov x, pindirs
    sub x, 0x10
    mov pindirs, x
    and x, 0xFFF0
    jmp x-- loop
    setr tmr, 0
    wait 0 irq 5 timeout stored
    mov osr, isr                ; amount << 24 | well << 22 | kind << 20
    out null, 22
    out y, 2
    mov isr, osr
    set x, 10
    jmp answer
stored:
    irq set 3
    irq set 1
stop:
    jmp stop
balk:
    irq set 4
    irq set 1
    jmp stop
gauge:
    out y, 2
    set x, 6
answer:                         ; well in Y, amount in ISR, digits of the reply in X
    mov pindirs, x
    irq set 2
    irq set 1
well:
    jmp !y this
    pull block
    pull block
    sub y, 1
    jmp well
this:
    pull block
    sub x, 6
    jmp !x level
    out y, 16
    mov x, isr
    sub x, y
    mov x, ::x
    and x, 1
    jmp x-- grant
    pull block
    jmp send
level:
    pull block
    out null, 20
    jmp send
grant:
    mov y, isr
    in null, 2
    out x, 8
    sub x, y
    mov pindirs, x
    out x, 2
    in x, 2
    in y, 8
    mov x, pindirs
    in x, 8
    in null, 12
    mov osr, isr
    set x, 10
    mov pindirs, x
send:
    set y, 0
digit:
    out x, 2
    add x, 1
    add y, x
    and y, 3
    mov x, y
    add x, y
    add x, tab
    mov pc, x
tab:
    set x, 0
    jmp put
    set x, 2
    jmp put
    set x, 6
    jmp put
    set x, 4
put:
    mov isr, x
    push block
    mov x, pindirs
    sub x, 1
    mov pindirs, x
    jmp x-- digit
    set x, 8
    mov isr, x
    push block
    jmp stop
