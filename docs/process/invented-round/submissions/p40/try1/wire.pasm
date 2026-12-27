; TARN, wire engine (E0). B0..B2 P0..P2, A0..A2 P8..P10, RDY P13. 1 tick = 2 ticks of the sheet.
; Queue (host): 0, four times (cap << 16 | level, min(cap, level) << 16 | 0x88), state << 18 | 0x70, four times level << 16 | 0x80.
; Then from E1: reply in pieces (low byte = digits << 4), 0 = end, then the check bits.
; Bit 3 of a piece: message of 4 bytes; OE bit 8: of 3 bytes.
; To E1 per symbol: advance - 1 in bits 31..29 and again in 24..22 (0..3 digit, 4 FENCE, 5 OPEN, 6 CLOSE, 7 = cut).
; OE register as memory: 0x2007 | position on the A ring << 4, later 0x2007 | digits left << 4.
; Flags from E1: 1 no reply, 3 survey. Flag 0: exchange over. P14, P15: well, from E1.
.config { in_base=0 out_base=0 out_count=16 set_base=13 set_count=1 autopush=true push_thresh=14 pull_thresh=32 in_shift_right=true out_shift_right=false }
.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
.macro pos p
    set x, \p<<4|0x2007
    jmp go
.endm
.macro rda
    mov x, pins
    and x, 0x700
.endm
.macro emit len                 ; next step: advance - 1 in X, position in Y; keeps OSR
    add x, 1
    add y, x
    and y, 7
    mov isr, osr
    mov osr, y
    out x, 31
    mov osr, isr
    xor x, y
    tw
    mov pins, x
    setr tmr, \len
.endm
.macro give
    pull block
    mov isr, osr
    push block
.endm
.macro tell                     ; symbol in X to E1
    in x, 4
    in x, 3
    in null, 4
    in x, 3
.endm
    mov pins, null
    set x, 0x2007
    mov pindirs, x
    mov isr, null
    pull block
rest:
    rda
    jmp x-- rest
    set pins, 1
    set y, 0
first:
    rda
    jmp !x first
    set pins, 0
    jmp chg
poll:
    rda
    jmp x!=y chg
    jmp tmr_z cut
    jmp poll
chg:
    setr tmr, 90
    rda
    mov isr, x
    mov osr, x
    out x, 25
    add x, tab
    mov pc, x
tab:
    pos 0
    pos 1
    pos 3
    pos 2
    pos 7
    pos 6
    pos 4
    pos 5
go:
    mov y, pindirs
    mov pindirs, x
    sub x, y
    sub x, 0x10
    mov y, isr
    in x, 7
    in x, 7
    and x, 0x70
    sub x, 0x60
    jmp !x closed
    jmp poll
cut:
    set x, 0x70
    in x, 7
    in x, 7
closed:
    setr tmr, 36
    mov x, pins                 ; hands over the two words of the well in the head
    xor x, 0xC000
    mov osr, x
    out null, 16
    out x, 2
    set y, 3
pl:
    jmp x!=y other
    pull block
    mov isr, osr
    push block
    pull block
    mov isr, osr
    push block
    jmp pn
other:
    pull block
    pull block
pn:
    jmp y-- pl
    tw
    wait 0 irq 1 timeout done
    wait 0 irq 3 timeout survey
    set y, 6                    ; OPEN
    set x, 5
    mov pins, x
    setr tmr, 32
    pull block
    pull block
    pull block
    pull block
    pull block
piece:
    pull block
    mov x, osr
    and x, 0xF8
    jmp !x fence
    or x, 0x2007
    mov pindirs, x
    and x, 0x40
    jmp !x digit
    mov x, pindirs
    or x, 0x100
    mov pindirs, x
digit:
    out x, 2
    tell
    emit 31
    mov x, pindirs
    sub x, 0x10
    mov pindirs, x
    and x, 0xF0
    jmp x-- digit
    jmp piece
survey:                         ; the first digit is 0; the other 7 of the first piece come from E1
    set y, 6
    set x, 5
    mov pins, x
    setr tmr, 31
    give
    give
    give
    give
    give
    set x, 0
    emit 31
    set x, 0
    tell
    jmp piece
fence:
    set x, 4
    tell
    emit 31
    mov isr, null               ; R R D D, each still to be turned left (R by bytes - 1, D by 5 * bytes)
    mov x, pindirs
    and x, 0x108
    pull block
    jmp !x two
    sub x, 8
    jmp !x four
    out null, 2                 ; 3 bytes
    out x, 4
    in x, 4
    out null, 9
    jmp turned
four:
    out null, 2
two:                            ; 2 or 10 bytes
    out null, 1
    out x, 4
    in x, 4
    out null, 5
turned:
    out x, 8
    in x, 8
    mov osr, isr
    set x, 0x2067
    mov pindirs, x
check:
    out x, 2
    emit 31
    mov x, pindirs
    sub x, 0x10
    mov pindirs, x
    and x, 0xF0
    jmp x-- check
    set x, 6
    emit 57
    tw
    mov pins, null
done:
    rda
    jmp x-- done
    irq set 0
stop:
    jmp stop
