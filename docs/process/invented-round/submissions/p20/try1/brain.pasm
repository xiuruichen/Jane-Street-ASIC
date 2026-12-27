; HAGGLE, judgement. Every message comes as: 8 words with a nibble (six cells in bits 26..31, first cell lowest),
; the word of the host (0..7 256 - floor, 8..15 255 - limit, 16..23 load, 24..27 tag), two own words that engine 0 gives back
; (the four bytes, the right check), 4 words with a nibble.
; To engine 0: four bytes, right check (both come back), reply to a good message, AGAIN.
; Flags: 1 send AGAIN, 2 send the reply, 3 no answer will follow, 4 stage 2, 5 second part, 6 wrong triplet.
.config { out_base=0 out_count=16 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }

.macro pair kh, kl
    out x, 3
    sub x, 3
    jmp !x \@c
    sub x, 1
    jmp !x \@a
    sub x, 1
    jmp !x \@b
    sub x, 1
    jmp !x \@z
    irq set 6
\@z:
    in null, 2
    jmp \@e
\@a:
    xor y, \kl
    set x, 1
    jmp \@p
\@b:
    xor y, \kh
    set x, 2
\@p:
    in x, 2
    set x, 0x200
    mov x, ::x
    xor y, x
    jmp \@e
\@c:
    xor y, \kh|\kl
    set x, 3
    in x, 2
\@e:
.endm
.macro fold
    out x, 4
    out y, 4
    xor x, y
    out y, 3
    xor x, y
.endm

    mov pindirs, null
msg:
    mov isr, null
    set y, 0
nl:
    pull block
    out null, 26
    mov x, y
    add y, x                    ; three sums: 0..10 D reversed, 11..21 U, 22..29 parities
    pair 0x0802, 0x4004
    pair 0x2008, 0x1001
    jmp isrf full
    jmp nl
full:
    wait 1 irq 5 timeout data
    mov osr, isr
    out x, 16
    out y, 16
    jmp x!=y bad
    wait 1 irq 6 timeout good
bad:
    irq clear 6
    irq set 1
    jmp msg
good:
    wait 0 irq 4 timeout stop
    mov x, pindirs
    and x, 0x60
    jmp !x stop
    and x, 0x20
    jmp !x gd
    irq set 4
    irq set 2
    jmp msg
gd:
    irq set 3
    irq set 2
stop:
    jmp stop

data:
    push block
    mov osr, y
    fold
    mov isr, ~x
    fold
    mov y, osr
    mov osr, ::x
    out null, 28
    in osr, 4
    mov x, ~y
    in x, 8
    mov osr, ::isr
    out null, 16
    mov isr, osr
    push block
    pull block
    mov y, osr
    out null, 24
    mov pindirs, osr            ; tag
    pull block
    mov x, osr
    and x, 0xFF00
    add x, y
    xor x, y
    mov x, ::x
    and x, 0x8000
    jmp !x pr
    irq set 3                   ; price too high
pr:
    out x, 8
    mov isr, x
    out null, 8
    out x, 8
    in osr, 8
    add x, y
    xor x, y
    and x, 0x100
    jmp x-- po
    set x, 1                    ; power too small
    jmp ca
po:
    set x, 0
ca:
    wait 1 irq 3 timeout cb
    add x, 2
cb:
    jmp !x take
    mov y, x
    mov x, pindirs
    or x, 0x40
    jmp hd
take:
    mov osr, y
    out null, 16
    out x, 8
    mov osr, isr
    out null, 8
    mov y, osr
    add y, x
    mov x, pindirs
    or x, 0x20
hd:
    mov pindirs, x              ; head of the reply
    mov osr, isr
    mov isr, null
    in y, 8
    mov y, osr
    and x, 0xF
    or x, 0x80
    xor x, y
    and x, 0xFF
    jmp !x he
    mov x, pindirs              ; not a fitting OFFER: type 0 = no reply
    and x, 0xF
    mov pindirs, x
he:
    mov y, isr
    mov isr, pindirs
    in y, 8
    irq set 3
cp:
    mov osr, isr
    set y, 0xFF0F
    out x, 1
    jmp !x v0
    xor y, 0x0828
v0:
    out x, 1
    jmp !x v1
    xor y, 0x0841
v1:
    out x, 1
    jmp !x v2
    xor y, 0x0882
v2:
    out x, 1
    jmp !x v3
    xor y, 0x0814
v3:
    out x, 1
    jmp !x v4
    xor y, 0x0444
v4:
    out x, 1
    jmp !x v5
    xor y, 0x0488
v5:
    out x, 1
    jmp !x v6
    xor y, 0x0411
v6:
    out x, 1
    jmp !x v7
    xor y, 0x0422
v7:
    out x, 1
    jmp !x v8
    xor y, 0x0282
v8:
    out x, 1
    jmp !x v9
    xor y, 0x0214
v9:
    out x, 1
    jmp !x v10
    xor y, 0x0228
v10:
    out x, 1
    jmp !x v11
    xor y, 0x0241
v11:
    out x, 1
    jmp !x v12
    xor y, 0x0111
v12:
    out x, 1
    jmp !x v13
    xor y, 0x0122
v13:
    out x, 1
    jmp !x v14
    xor y, 0x0144
v14:
    out x, 1
    jmp !x v15
    xor y, 0x0188
v15:
    in y, 16
    push block
    wait 1 irq 3 timeout dn
    mov x, pindirs
    and x, 0xF
    or x, 0x70
    mov isr, x
    set x, 1
    wait 0 irq 4 timeout s2
    jmp s1
s2:
    set x, 2
s1:
    in x, 8
    jmp cp
dn:
    pull block
    mov isr, null
    in osr, 16
    irq set 5
    jmp nl
