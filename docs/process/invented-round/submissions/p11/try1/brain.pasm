; LADLE cartridge, reply engine (E1). Its queue comes from E0 (see there), its pushes are the reply bytes for E0.
; The line coder drives the unused pin P7 and serves as CRC feeder. Flag 1: TELL, no reply.
.config { out_base=7 out_count=1 in_shift_right=true out_shift_right=true pull_thresh=16 }

.macro send                             ; the byte in OSR[7:0] to E0 and to the CRC
    mov isr, osr
    push block
    out line, 8
.endm
.macro head cnt                         ; ISR[31:24] request header, X verdict
    mov osr, isr
    out null, 26
    in x, 2
    in osr, 3
    in \cnt, 3
    in null, 24
    mov osr, isr
    push block
    out line, 8
.endm
.macro sum                              ; hub's byte in OSR[7:0], hail byte in Y[7:0]
    out line, 8
    mov osr, y
    out line, 8
.endm

    cfg coder_tx mode=nrz en
    crc reset
    crc enable
    pull block
    mov y, osr
    pull block
    mov isr, osr
    out null, 24
    sum
    jtab kinds, 24, 2
kinds:
    jmp look
    jmp draw
    jmp note
    irq set 1
stop:
    jmp stop

look:
    pull block
    mov y, osr
    pull block
    out null, 24
    mov x, osr
    sum
    set y, 6
    sub y, x                            ; bytes to send
    set x, 0
    head y
    pull block                          ; heat | wear is of no use here
    out null, 16
    set x, 6
    sub x, y
skip:
    pull ifempty block
    jmp x-- drop
    jmp first
drop:
    out null, 8
    jmp skip
more:
    pull ifempty block
first:
    send
    sub y, 1
    jmp !y check
    jmp more

note:
    mov osr, isr
    out null, 29
    mov x, osr
text:
    pull block
    mov y, osr
    pull block
    out null, 24
    sum
    sub x, 1
    jmp !x kept
    jmp text
kept:
    set x, 3
    set y, 0
    head y
check:
    in crc, 8
    in null, 24
    push block
    jmp stop

draw:                                   ; Y stays the first hail word: stock in bits 23:8
    pull block
    pull block
    out null, 24
    in osr, 8
    out line, 8
    mov osr, y
    out null, 8
    out line, 8
    pull block
    pull block
    out null, 24
    in osr, 8
    out line, 8
    mov osr, y
    out null, 16
    out line, 8
    mov osr, isr
    out null, 16
    mov x, osr                          ; amount
    mov osr, y
    out null, 8
    out y, 16
    sub y, x
    mov osr, y
    out null, 31
    out x, 1
    jmp !x grant
    mov y, ~y
    add y, 1
    set x, 1
    jmp both
grant:
    set x, 2
both:
    mov osr, isr
    out null, 10
    in x, 2
    in osr, 3
    set x, 2
    in x, 3
    in null, 24
    mov osr, isr
    push block
    out line, 8
    mov osr, y
    send
    send
    jmp check
