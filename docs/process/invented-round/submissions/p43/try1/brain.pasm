; DOSELANE head, decision engine (E1). Queue: own unit (host), all bytes of the message (E0), then the parameters
; open, stock, gauge 0-3 (E0 forwards them only when the check is right). Reply bytes go to E0, each twice.
; OE bits P4-P11 (unused pins) hold tag<<4 | own unit.
.config { in_base=0 out_base=4 out_count=8 in_shift_right=false out_shift_right=true }

.macro emit                     ; X = byte
    mov isr, x
    push block
    in x, 8
    in null, 24
    push block
.endm
.macro emit_last
    mov isr, x
    push block
    in x, 8
    set x, 1
    in x, 8
    in null, 16
    push block
.endm
.macro byte0 kind
    mov x, pindirs
    and x, 0xF0
    or x, \kind
    emit
.endm
.macro byte1 n
    mov osr, pindirs
    out null, 4
    out x, 8
    and x, 0xF0
    or x, \n
.endm

    pull block
    mov x, osr                  ; own unit
    pull block
    out isr, 4                  ; kind
    mov y, osr
    jmp x!=y none
    pull block
    out y, 4                    ; load bytes
    jtab table, 0, 4
none:
    mov isr, null
    push block
stop:
    jmp stop
table:
    jmp unknown
    jmp dose
    jmp gauge
    jmp unknown
    jmp unknown
    jmp unknown
    jmp label
    jmp unknown
    jmp unknown
    jmp unknown
    jmp unknown
    jmp unknown
    jmp unknown
    jmp unknown
    jmp unknown
    jmp unknown

.macro keep                     ; tag and own unit to scratch
    mov isr, osr
    in x, 4
    mov pindirs, isr
.endm

dose:
    keep
    pull block
    mov x, osr                  ; valve
    pull block
    mov y, osr
    pull block
    mov isr, osr
    in y, 8                     ; amount
    pull block
    pull block                  ; P Q
    pull block                  ; open
valve:
    jmp !x valved
    out null, 1
    jmp x-- valve
valved:
    out y, 1
    jmp !y locked
    pull block                  ; stock
    mov x, osr
    mov y, isr
    sub x, y
    mov osr, x
    out y, 16
    out null, 15
    out x, 1
    jmp x-- short
    byte0 8
    byte1 2
    emit
    mov osr, y
    out x, 8
    emit
    out x, 8
    emit_last
    jmp stop

locked:
    set y, 1
    jmp refuse
short:
    set y, 2
    jmp refuse
unknown:
    keep
    add y, 2
skip:
    pull block                  ; load, P, Q and the word that says the check is right
    jmp y-- skip
    set y, 3
refuse:
    byte0 14
    byte1 1
    emit
    mov x, y
    emit_last
    jmp stop

label:
    keep
    add y, 2
skipl:
    pull block
    jmp y-- skipl
    byte0 10
    byte1 0
    emit_last
    jmp stop

gauge:
    keep
    pull block
    mov y, osr                  ; index
    pull block
    pull block
    pull block
    pull block                  ; P Q open stock
    mov x, y
gskip:
    pull block
    jmp x-- gskip
    mov isr, osr
    in y, 8                     ; value<<8 | index
    mov y, isr
    byte0 9
    byte1 3
    emit
    mov osr, y
    out x, 8
    emit
    out x, 8
    emit
    out x, 8
    emit_last
    jmp stop
