; Dramline, deciding engine (E1). Words: least, want (host), 4 words of the ASK (copies), then the answer.
; Pushes go to E0 and are sent. E0 returns a copy of each, which is then put through the check.
; q is kept in the OE bits of P1-P8, which are not wired.
.config { in_shift_right=true out_shift_right=true pull_thresh=32 out_base=1 out_count=8 }

.macro check                            ; next byte of OSR; Y = p
    out x, 8
    add y, x
    in y, 8
    in y, 8
    in null, 21
    mov y, isr
    and y, 255
    mov x, pindirs
    mov isr, x
    in null, 1
    mov x, isr
    xor x, y
    mov isr, y
    mov y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, 1
    mov pindirs, y
    mov y, isr
.endm
.macro header kind                      ; first word: kind and the next byte of OSR
    set x, \kind
    in x, 8
    out x, 8
    in x, 8
    set x, 1
    in x, 16
    push block
.endm
.macro number                           ; second word: 16 bits of Y
    in y, 16
    set x, 1
    in x, 16
    push block
.endm

    pull block
    mov x, osr
    pull block
    mov y, osr
    pull block
    pull block
    pull block
    pull block
    pull block
    mov isr, osr
    jtab kinds, 4, 2
kinds:
    jmp stop
    jmp stop
    jmp grant
    out null, 16                        ; PART
    mov y, osr
    sub y, x
    mov osr, ::y
    out x, 1
    mov osr, isr
    out null, 8
    jmp !x take
    header 0x61
    pull block                          ; p and q as received
    out null, 16
    out y, 8
    out x, 8
    mov pindirs, x
    jmp half
take:
    header 0x53
    mov y, osr
    number
    pull block
    out null, 16
    out y, 8
    out x, 8
    mov pindirs, x
    jmp whole
grant:
    out null, 8
    header 0x53
    number
    out y, 8
    out x, 8
    mov pindirs, x
    pull block                          ; empty
whole:
    pull block
    check
    check
half:
    pull block
    check
    check
    in y, 8
    mov x, pindirs
    mov osr, x
    out null, 1
    in osr, 8
    in null, 16
    push block
stop:
    jmp stop
