; PLEDGE, decision engine (E1). Its line coder drives the unused pin P0 and serves as CRC feeder.
; Scratch store = OE bits of unused pins: P2-P9 tag, P10-P11 blocks before the first DROP block (2 = second chance
; not used, 1 = ASK repeated, 0 = AGAIN sent), P12 frame is an OFFER, P13 SEAL sent, P14 amount too small, P15 wait too long.
; Queue: scratch start value (host), then from E0 per answer: limits (least<<16 | most), bytes raw<<24 | value<<16 | status<<14.
; status 0 goes on, 3 good end, 1/2 broken; all ones = silence.
; E0 queue blocks: ASK, repeated ASK, AGAIN, DROP 1, 2, 3, SEAL (its first word from the host, the rest from here).
; CRC bank A: SEAL, init = state after 5A,tag (host); bank B: frames of the peer.
; Final flags: 0 done, 3 unsure, 4 declined, 5 refused, 6 silent, 7 garbled.
.config { in_base=0 out_base=0 out_count=16 in_shift_right=true out_shift_right=false push_thresh=32 }

.macro getb                     ; a byte that is not the last one, to the top of ISR
    pull block
    out line, 8
    out x, 8
    in x, 8
    out x, 2
    jmp x-- damaged
.endm
.macro gettag                   ; Y is kept, ISR counts from 0
    pull block
    out line, 8
    mov isr, osr
    out null, 8
    out x, 2
    jmp x-- damaged
    mov osr, isr
    out x, 8
    mov isr, y
    mov osr, pindirs
    out null, 22
    out y, 8
    xor x, y
    mov y, isr
    jmp x-- drain
.endm
.macro feed                     ; byte X[31:24] and its mirror ISR[31:24] to the CRC in wire order
    setr tmr, 26
\@l:
    mov osr, x
    out line, 1
    mov x, osr
    mov osr, isr
    out line, 1
    mov isr, osr
    jmp tmr_z \@d
    jmp \@l
\@d:
.endm

    pull block
    mov pindirs, osr
    cfg coder_tx mode=nrz en
    crc enable
answer:
    cfg crc_ctl bank=b
    crc reset
    pull block
    mov y, osr
    pull block
    mov x, ~osr
    jmp !x silent
    out line, 8
    out x, 8
    mov isr, x
    out x, 2
    jmp x-- damaged
    mov x, pindirs
    and x, 0x2000
    jmp x-- sealed
    mov x, isr
    xor x, 0xB4
    jmp !x offer
    xor x, 0x39                 ; 0xB4 ^ 0x8D
    jmp x-- drain
    set y, 0
    jmp rest
sealed:
    mov x, isr
    xor x, 0xE2
    jmp x-- drain
    set y, 3
rest:                           ; REFUSE and RECEIPT: tag, Y + 1 more bytes, check field
    gettag
field:
    getb
    jmp y-- field
    jmp tail

drain:                          ; damaged already, wait for its end
    pull block
    out null, 16
    out x, 2
    jmp !x drain
damaged:
    set y, 0
    jmp bad
silent:
    set y, 1
bad:
    mov x, pindirs
    and x, 0x2000
    jmp x-- unsure
    mov x, pindirs
    and x, 0x800
    jmp !x over
    mov x, pindirs
    and x, 0x3FC
    jmp !y again
    or x, 0x400
    mov pindirs, x
    jmp go
again:
    mov pindirs, x
    irq wait 1                  ; over the repeated ASK to AGAIN
go:
    irq set 2
    jmp answer
over:
    jmp !y garbled
    irq set 6
    jmp stop
garbled:
    irq set 7
    jmp stop
unsure:
    irq set 3
    jmp stop
received:
    irq set 0
stop:
    jmp stop

offer:
    gettag
four:
    getb
    jmp isrf limits
    jmp four
limits:                         ; ISR = wait, amount; Y = least, most
    mov osr, isr
    out x, 16
    mov isr, y
    and y, 0xFFFF
    sub y, x                    ; negative if wait > most
    mov x, y
    out y, 16                   ; amount
    in null, 16
    mov osr, x
    mov x, isr
    sub x, 1
    sub x, y                    ; negative if least <= amount
    mov isr, ~x
    out x, 1
    in x, 1
    in null, 16                 ; bit 15 too long, bit 14 too small
    mov x, isr
    and x, 0xC000
    or x, 0x1000
    mov isr, y
    mov y, pindirs
    or x, y
    mov pindirs, x
    mov y, isr
    in null, 16
two:
    getb
    jmp isrf token
    jmp two
token:
    in null, 16
    mov x, isr
    add y, x
    and y, 0xFFFF               ; key
    cfg crc_ctl bank=a          ; its check field is made while the peer's still comes in
    crc reset
    in y, 8
    mov x, isr
    mov isr, ::y
    feed
    in y, 16
    mov x, isr
    mov osr, ::y
    out null, 8
    mov isr, osr
    feed
    cfg crc_ctl bank=b

tail:                           ; check field and end of the frame; Y is kept
    pull block
    out null, 8
    out x, 8
    in x, 8
    out x, 2
    jmp x-- damaged
    pull block
    out null, 8
    out x, 8
    in x, 8
    out x, 2
    jmp !x drain
    xor x, 3
    jmp x-- damaged
    in crc, 16
    mov osr, isr
    mov isr, y
    out x, 16
    out y, 16
    xor x, y
    jmp x-- damaged
    mov osr, pindirs
    out null, 16
    out x, 2                    ; cause
    out y, 1
    jmp y-- received
    out y, 1
    jmp y-- decide
    irq set 5
    jmp stop
decide:
    mov y, isr
    jmp x-- reply               ; X = cause - 1 = DROP blocks to skip
    mov osr, y
    out null, 16
    out x, 8
    out y, 8
    in y, 9
    in x, 9
    set x, 1
    in x, 14
    push block
    cfg crc_ctl bank=a
    in crc, 16
    mov osr, isr
    out x, 8
    out y, 8
    or x, 0x100
    in y, 9
    in x, 9
    in null, 14
    push block
    push block                  ; the word that comes back
    mov x, pindirs
    or x, 0x2000
    mov pindirs, x
    set x, 3
reply:
    mov osr, pindirs
    out null, 20
    out y, 2
    add x, y
    jmp skip
skip1:
    irq wait 1
skip:
    jmp x-- skip1
    irq set 2
    mov x, pindirs
    and x, 0x2000
    jmp x-- answer
    pull block                  ; comes when DQ is free again
    irq set 4
    jmp stop
