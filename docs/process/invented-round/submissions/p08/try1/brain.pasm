; PARLEY, thinking engine (E1). Queue: ceiling (host), then the received bits. The line coder on the unused pin P7 feeds the CRC.
; The CRC starts from the check of the ASK (host); after the 22 bits of WANT before its check it holds the check of WANT,
; which is the start value of the VERDICT.
.config { out_base=7 out_count=1 push_thresh=22 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro bit
    pull block
    in osr, 1
    out line, 1
.endm
    cfg coder_tx mode=nrz en
    crc reset
    crc enable
    pull block
    mov y, osr
    mov isr, null
    bit
    bit
    mov osr, isr
    out null, 30
    out x, 2
    sub x, 2
    jmp x-- more
    in null, 4                  ; CONTENT: 18 bits
more:
    bit
    jmp isrf all
    jmp more
all:
    mov osr, isr
    push block
    out null, 10
    out x, 2
    sub x, 2
    jmp !x content
    out x, 8
    mov isr, x                  ; most
    sub x, y
    sub x, 1
    mov x, ::x
    and x, 1
    jmp x-- full
    out x, 8
    mov isr, x                  ; least
    sub x, y
    sub x, 1
    mov x, ::x
    and x, 1
    jmp x-- trimmed
    mov x, isr
    sub x, y
    mov y, x
    set x, 11
    mov isr, null
    in x, 4
    in y, 8
    set y, 16
    jmp tell
trimmed:
    set x, 7
    mov isr, null
    in x, 4
    in y, 8
    out y, 4
    jmp tell
full:
    mov y, isr
    out null, 8
    set x, 3
    mov isr, null
    in x, 4
    in y, 8
    out y, 4
tell:
    mov osr, isr
    out null, 20
    out line, 12
    nop [15]
    in crc, 8
    set x, 1
    in x, 12
    push block
    mov isr, y
    push block
stop:
    jmp stop
content:
    mov isr, null
    push block
    jmp stop
