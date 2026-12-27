; QUARTERDECK, decisions and reply data (E1). DA P1, DB P2, BEAT P14 (read).
; Queue: header << 26, AMOUNT << 20 if any, then for rails 0..3 V | H << 16, for rails 0..3 (cap - H) | cap << 16,
; for rails 0..3, 0..2 H | 1 << 12. MODE is kept in OE bits 5..4.
.config { in_base=0 out_base=0 out_count=16 set_base=1 set_count=2 push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro skip                     ; Y words, then one into OSR
\@s:
    pull block
    jmp y-- \@s
.endm
.macro neg to
    mov x, ::x
    and x, 1
    jmp x-- \to
.endm
    mov pins, null
    set x, 6
    mov pindirs, x
    pull block
    out null, 26
    mov x, osr
    and x, 0x30
    add x, 6
    mov pindirs, x
    out x, 2
    out y, 2
    jmp !x ask
    sub x, 1
    jmp !x probe
    sub x, 1
    jmp !x stop
    add y, 4                    ; YIELD
    pull block
    out null, 20
    mov isr, osr
    skip
    out x, 16                   ; cap - H
    mov y, isr
    sub x, y
    mov y, x
    neg over
    mov isr, null
    set x, 2
    in x, 2
    out x, 16
    sub x, y
    jmp yield
over:
    mov isr, null
    set x, 1
    in x, 2
    out x, 16
yield:
    in x, 12
    set x, 1
    in x, 18
    jmp reply
probe:
    out x, 2
    add y, 8
    add x, 1
    mov isr, x
    jmp p2
p1:
    pull block
    sub y, 1
p2:
    jmp y-- p1x
    set x, 7
    mov osr, x
    set y, 0
    jmp send
p1x:
    add y, 1
    jmp p1
ask:
    pull block
    out null, 20
    mov isr, osr
    skip
    mov y, isr                  ; AMOUNT
    out x, 16                   ; V
    mov isr, x
    sub x, y
    neg less
    set x, 2
    jmp compose
less:
    mov x, pindirs
    and x, 0x10
    jmp !x half
    mov x, isr
    jmp !x none
    mov y, x
    set x, 1
    jmp compose
half:
    mov x, pindirs
    and x, 0x20
    jmp !x none
    mov x, isr
    mov isr, y
    in null, 1
    mov y, isr
    sub x, y
    neg none
    jmp !y none
    set x, 1
    jmp compose
none:
    set x, 0
    set y, 0
compose:                        ; X: LEAD, Y: GRANT, OSR: H
    mov isr, null
    in x, 2
    in y, 12
    mov x, pindirs
    and x, 0x30
    sub x, 0x30
    jmp !x quote
    mov x, osr
    sub x, y
    jmp left
quote:
    mov x, osr
left:
    in x, 12
    set x, 1
    in x, 6
reply:
    mov osr, isr
    mov isr, null
    set y, 0
send:                           ; OSR with a one above the last quarter, ISR: words to follow, Y: position
    out x, 2
    add y, x
    and y, 3
    mov x, y
    add x, y
    xor x, y
    mov pins, x
    wait 1 gpio 14
    wait 0 gpio 14
    nop [11]
    mov x, osr
    sub x, 1
    jmp x-- send
    mov x, isr
    jmp !x fin
    sub x, 1
    mov isr, x
    pull block
    jmp send
fin:
    mov pins, null
    irq set 0
stop:
    jmp stop
