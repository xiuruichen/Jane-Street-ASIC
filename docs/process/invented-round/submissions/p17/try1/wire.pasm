; SLUICE, wire engine. SAY P0, TICK P1, BACK P2, RDY P3, ASK P8, CALL P9.
; OE bits 15..4 hold the comb mask of the body bit in work: A0..A4 = 15..11, B0..B6 = 10..4; OE 3..0 = 1 always.
; Y = N << 16 | running combs in 15..4. The body bits run 12 bits late, so the check bits never go into the combs.
.config { in_base=8 out_base=0 out_count=16 set_base=1 set_count=1 jmp_pin=9
          push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }

.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
.macro rot                      ; next comb mask
    mov osr, pindirs
    out null, 4
    out x, 1
    out null, 6
    jmp !x \@n
    out x, 1
    jmp !x \@b
    set x, 0x840F
    jmp \@w
\@b:
    mov osr, pindirs
    out null, 1
    mov x, osr
    or x, 0x400
    jmp \@w
\@n:
    out x, 1
    jmp !x \@z
    mov osr, pindirs
    out null, 1
    mov x, osr
    xor x, 0x8408
    jmp \@w
\@z:
    mov osr, pindirs
    out null, 1
    mov x, osr
    or x, 8
\@w:
    mov pindirs, x
.endm

    mov pins, null
    set x, 0x081F
    mov pindirs, x
    set y, 0xF800
    mov isr, null
    pull block
    set x, 8
    mov pins, x                 ; RDY
    wait 1 gpio 9
    mov pins, null
    setr tmr, 36
    set x, 11
f:
    tw
    set pins, 1
    setr tmr, 22 [7]
    jmp pin f2
    jmp end
f2:
    in pins, 1
    tw
    set pins, 0
    setr tmr, 22
    add y, 0x8000
    add y, 0x8000
    jmp x-- f

lp:
    tw
    set pins, 1
    setr tmr, 22 [7]
    jmp pin l2
    jmp end
l2:
    in pins, 1
    rot
    tw
    set pins, 0
    setr tmr, 22
    mov x, isr
    mov osr, x
    out null, 12
    mov isr, osr
    push block                  ; the last 20 body bits
    mov isr, x
    out x, 1
    jmp !x l3
    mov x, pindirs
    and x, 0xFFF0
    xor y, x
l3:
    add y, 0x8000
    add y, 0x8000
    jmp lp

end:                            ; 10 ticks after the rise of the closing pulse
    setr tmr, 56
    in null, 4
    mov x, isr
    xor x, y
    and x, 0xFFF0
    jmp !x en
    irq set 5                   ; damaged
en:
    mov osr, y
    out null, 16
    set pins, 0
    mov isr, ~null
    in osr, 16
    push block
    set y, 6
fw:                             ; seven words of the host
    pull block
    mov isr, osr
    push block
    jmp y-- fw
    set y, 0x07F0
    set x, 0x840F
    mov pindirs, x
    tw
    wait 1 irq 4 timeout rep
quiet:
    irq set 0
stop:
    jmp stop

rep:
    set x, 4
    mov pins, x                 ; BACK
    setr tmr, 25
    pull block
    mov osr, ::osr
nb:
    out x, 1
    mov isr, osr
    jmp !x b0
    mov x, pindirs
    and x, 0xFFF0
    xor y, x
    set x, 5
    jmp bo
b0:
    set x, 4
bo:
    mov pins, x
    tw
    set pins, 1
    setr tmr, 22
    rot
    mov osr, isr
    mov x, osr
    sub x, 1
    jmp !x nc
nf:
    tw
    set pins, 0
    setr tmr, 22
    jmp nb
nc:
    wait 0 irq 6 timeout over
    pull block
    mov x, osr
    jmp !x cb
    mov osr, ::osr
    jmp nf
cb:                             ; the combs
    irq set 6
    set pins, 0
    setr tmr, 22
    mov x, y
    or x, 8
    mov osr, ::x
    out null, 16
    jmp nb
over:
    tw
    set pins, 0 [17]
    mov pins, null
    jmp quiet
