; TARN, checking engine (E1). Queue: symbols from E0 (see there). After the last symbol E0 gives the host's words:
;   cap << 16 | level, min(cap, level) << 16 | 0x88, both of the well in the head;
;   for an accepted SURVEY then state << 18 | 0x70 and four times level << 16 | 0x80
; Then this engine gives E0 the reply in pieces (up to 3 bytes, low byte = digits << 4), 0 = end, and starts again:
; E0 gives it the digits of the reply and FENCE like those of a request, and it answers with the check bits.
; D and R: CRC bank a with x^8+1 and bank b with x^4+1 are registers that only rotate. Per byte bank a gets its 8 bits and
; 3 zeros, bank b two zeros and the parity. After the message zeros bring both into place.
; The line coder would drive P0, but E0 has priority there. The well stands on P14 and P15 for E0.
; OE register: bit 1 parity of this byte, 13..2 digits, 15 and 14 on. Flags 1: no reply, 2: reply, 3: survey, 4: refused.
.config { out_base=0 out_count=16 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=false }
.macro drain
\@d:
    jmp !ltx_empty \@d
    nop
.endm
.macro chk
    pull block
    out x, 1
    jmp x-- sp2
    out line, 2
.endm
.macro neg to
    mov x, ::x
    and x, 1
    jmp x-- \to
.endm
    cfg coder_tx mode=nrz en
start:
    cfg crc_ctl bank=b
    crc reset
    cfg crc_ctl bank=a
    crc reset
    crc enable
    set x, 0xC000
    mov pindirs, x
    mov isr, null
    wait 0 irq 2 timeout rd
    pull block
    out x, 3
    sub x, 5
    jmp !x rd
    sub x, 1
    jmp !x shape
drn:
    pull block
    out x, 1
    jmp x-- sp2
    jmp drn
sp2:
    out x, 2
bad:
    sub x, 2
    jmp !x shape
b2:
    sub x, 1
    jmp x-- drn
cut:
    set x, 1
    jmp e0
shape:
    set x, 2
    jmp e0
wrong:
    set x, 3
e0:
    set y, 0
    jmp err
rd:
    pull block
    out x, 1
    jmp x-- sp
    out line, 2
    out null, 5
    out x, 2
    in x, 2
    add x, 1
    and x, 2
    jmp !x ev
    mov x, pindirs
    xor x, 2
    jmp st
ev:
    mov x, pindirs
st:
    add x, 4
    mov pindirs, x
    and x, 0xC
    jmp x-- rd
    mov osr, null               ; end of a byte
    out line, 3
    mov x, pindirs
    drain
    cfg crc_ctl bank=b
    out line, 2
    and x, 2
    jmp !x even
    mov osr, ~null
    mov x, pindirs
    xor x, 2
    mov pindirs, x
even:
    out line, 1
    drain
    cfg crc_ctl bank=a
    mov x, pindirs
    and x, 0x3FFC
    sub x, 0x10
    jmp x-- rd
    mov y, isr                  ; head
    in null, 11
    mov pins, isr
    mov isr, y
    jmp rd
sp:
    out x, 2
    jmp !x fence
    jmp bad
fence:
    wait 0 irq 2 timeout sent
    mov x, pindirs
    and x, 0xC
    jmp x-- drn
    mov x, pindirs
    and x, 0x3FFC
    jmp !x drn
    sub x, 0xA1
    mov x, ::x
    and x, 1
    jmp !x drn
    mov osr, null
    mov x, pindirs
    and x, 0x70
t1:
    jmp !x t2
    out line, 5
    sub x, 0x10
    jmp t1
t2:
    mov x, pindirs
    sub x, 0x10
    and x, 0x30
    drain
    cfg crc_ctl bank=b
t3:
    jmp !x t4
    out line, 1
    sub x, 0x10
    jmp t3
t4:
    drain
    cfg crc_ctl bank=a
six:                            ; check: twice two digits for bank a, then two for bank b (flags 5, 6)
    chk
    chk
    wait 0 irq 5 timeout s2
    irq set 5
    jmp six
s2:
    wait 0 irq 6 timeout s3
    irq set 6
    drain
    cfg crc_ctl bank=b
    jmp six
s3:
    pull block
    out x, 3
    sub x, 6
    jmp !x close
    jmp b2
close:
    jmp !crc_ok wrong
    cfg crc_ctl bank=a
    jmp !crc_ok wrong
    mov osr, y
    out null, 24
    out x, 3
    sub x, 1
    jmp !x survey
    sub x, 1
    jmp !x gauge
    sub x, 1
    jmp !x dose
    sub x, 1
    jmp !x label
    set x, 4
    jmp err
label:
    mov x, pindirs
    and x, 0x3FFC
    sub x, 0x20
    and x, 0x3F80
    jmp x-- form
    irq set 1
stop:
    jmp stop
survey:
    mov x, pindirs
    and x, 0x3FFC
    sub x, 0x10
    jmp x-- form
    mov x, y
    and x, 0x18
    jmp x-- form
    irq set 3
    pull block
    pull block
    pull block
    out null, 6
    out x, 26
    mov isr, y
    in x, 26
    push block
    set y, 3
sl:
    pull block
    mov isr, osr
    push block
    jmp y-- sl
    jmp fin
form:
    set x, 5
err:
    pull block
    jmp refuse
over:
    set x, 6
    jmp r2
dry:
    set x, 7
r2:
    irq set 4
    mov osr, isr
    out y, 8
refuse:                         ; reason in X, tag in Y
    mov osr, x
    mov isr, null
    set x, 0x1C
    in x, 5
    in y, 3
    in osr, 8
    set x, 0x80
    in x, 16
    push block
    pull block
    wait 1 irq 4 timeout fin
    mov isr, osr
    push block
fin:
    mov isr, null
    push block
    irq set 2
    jmp start
gauge:
    mov x, pindirs
    and x, 0x3FFC
    sub x, 0x10
    jmp x-- form
    pull block
    out null, 16
    out x, 16
    mov isr, y
    mov y, x
    jmp three
dose:
    mov x, pindirs
    and x, 0x3FFC
    sub x, 0x40
    jmp x-- form
    mov osr, isr
    out null, 24
    out x, 8
    jmp !x form
    mov osr, isr
    out null, 8
    out x, 16
    jmp !x form
    mov y, x
    pull block
    out x, 16
    sub x, y
    neg over
    out x, 16
    sub x, y
    mov y, x
    neg dry
    mov osr, isr
    out x, 8
    mov isr, x
three:                          ; head in ISR, number in Y
    in y, 16
    set x, 0xC0
    in x, 8
    push block
    pull block
    jmp fin
sent:                           ; E0 turns them
    cfg crc_ctl bank=b
    in crc, 4
    in crc, 4
    cfg crc_ctl bank=a
    in crc, 8
    in crc, 8
    in null, 8
    push block
    jmp stop
