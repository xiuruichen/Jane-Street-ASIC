; Carousel head, wire engine. P7 LINE, P13 READY.
; Queue: go, four words of the host that are passed on to engine 1 after a message, one word that engine 1 keeps here,
; then the reply in pairs of bytes: 15..8 the first, 7..0 the second, bit 16 = more follow. A pair of 0 = no reply.
; To engine 1: each byte as byte << 14 | 1 << 26; at the end all ones, the correction, the last four bytes.
.config { in_base=7 out_base=7 out_count=1 set_base=13 set_count=1
          push_thresh=8 pull_thresh=32 in_shift_right=false out_shift_right=true }

.macro iv                       ; one interval of width Y after the last edge: 30 + 20 Y
    mov x, y
    wait 1 irq 7 timeout \@a
\@a:
    jmp x-- \@b
    jmp \@c
\@b:
    jmp \@a [18]
\@c:
    mov pins, ~pins
    setr tmr, 25
.endm

    mov pins, ~null
    mov pindirs, null
    set pins, 0
    set pindirs, 1
    mov isr, null
    pull block                  ; go
    wait 1 pin 0
    set pins, 1
    wait 0 pin 0
    setr tmr, 110
    set pins, 0
    wait 1 edge 0 timeout brk
    setr tmr, 110
    wait 1 edge 0 timeout brk
    setr tmr, 37
    jmp sl

bs:
    set x, ss
    jmp isrf by
ss:                             ; last width S
    wait 1 edge 0 timeout ss1
    jmp end
ss1:
    setr tmr, 19
    wait 1 edge 0 timeout ss2
    setr tmr, 37
    in null, 1
    jmp bm
ss2:
    setr tmr, 48
    wait 1 edge 0 timeout brk
    setr tmr, 37
    set x, 1
    in x, 1
    jmp bl

bm:
    set x, sm
    jmp isrf by
sm:                             ; last width M
    wait 1 edge 0 timeout sm1
    setr tmr, 37
    set x, 1
    in x, 1
    jmp bs
sm1:
    setr tmr, 19
    wait 1 edge 0 timeout sm2
    jmp end
sm2:
    setr tmr, 48
    wait 1 edge 0 timeout brk
    setr tmr, 37
    in null, 1
    jmp bl

bl:
    set x, sl
    jmp isrf by
sl:                             ; last width L
    wait 1 edge 0 timeout sl1
    setr tmr, 37
    in null, 1
    jmp bs
sl1:
    setr tmr, 19
    wait 1 edge 0 timeout sl2
    setr tmr, 37
    set x, 1
    in x, 1
    jmp bm
sl2:
    setr tmr, 48
    wait 1 edge 0 timeout brk
    jmp end

by:                             ; a byte is complete; Y keeps the last four
    mov osr, x
    mov x, isr
    mov isr, y
    in x, 8
    mov y, isr
    set x, 1
    mov isr, x
    in null, 4
    in y, 8
    in null, 14
    push block
    mov pc, osr

brk:
    wait 1 pin 0
    irq set 1
stop:
    jmp stop

end:
    setr tmr, 170
    mov isr, ~null
    push block
    mov osr, y
    out x, 8
    out y, 8
    add x, y
    mov isr, x
    in null, 4
    add x, y
    in x, 10
    push block                  ; (c0 + c1) << 14 | 2 c0 + c1
    sub x, y
    sub x, y
    mov isr, osr
    in y, 8
    in x, 8
    push block
    set y, 4
fw:
    pull block
    mov isr, osr
    push block
    jmp y-- fw
    pull block
    mov x, osr
    jmp !x quiet
    wait 1 irq 7 timeout tx
tx:
    set y, 2
    mov pindirs, ~null
    mov pins, null              ; first falling edge
    setr tmr, 25
    iv
    iv
    jmp wd
nw:
    mov x, isr
    jmp !x cl
    pull block
wd:
    mov osr, ::osr
    out null, 15
    out x, 1
    mov isr, x
bt:
    out x, 1
    add y, 1
    add y, x
    mov x, y
    sub x, 3
    and x, 0x8000
    jmp x-- ok
    sub y, 3
ok:
    iv
    jmp osre nw
    jmp bt
cl:
    iv
    nop [18]
    mov pindirs, null
quiet:
    irq set 0
    jmp stop
