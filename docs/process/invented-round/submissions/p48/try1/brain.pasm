; CISTERN cartridge, ledger engine (E1). One tick = 2 clocks.
; First word: start of the sum (90) with -id in bits 31:28. Then the words of E0, one per nibble.
; Everything pushed goes to the queue of E0. During the mark of the reply E0 returns every word, in order:
;   L (body for LOOK), D (stock:free), F (stock:room), H (header of the reply), V (floor:want), C (check).
; Flags as in wire.pasm; 7: the sum is that of the reply.
; Notes: CRC bank b (always crc_ok) = DRAW or FILL. matchm = 0 with matchv = 0 (always match) = FILL, or no body.
.config { in_shift_right=false out_shift_right=true pull_thresh=32 }

.macro sled                             ; Y += X * n after a jump to sled + 15 - n
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
    add y, x
.endm
.macro reduce m
    sub y, \m
    mov osr, ::y
    out x, 1
    jmp !x \@ok
    add y, \m
\@ok:
.endm
.macro again                            ; a word goes round once more
    pull block
    mov isr, osr
    push block
.endm
.macro flip                             ; ISR = nibbles of OSR in reverse order
    set x, 7
\@l:
    in osr, 4
    out null, 4
    jmp x-- \@l
.endm

    cfg crc_ctl bank=a
    pull block
    mov y, osr
    set x, 3
loop:
    pull block
    mov isr, ~osr
    jtab heard, 0, 4
heard:
    sled
    sub x, 1
    jmp !x low
    sub x, 15
    jmp !x high
    sub x, 2
    jmp !x four
    add x, 23
check:
    wait 1 irq 0 timeout loop
    flip                                ; last 8 nibbles: DRAW floor:want, FILL amount:(header)
    jmp !match keep
    mov osr, isr
    out null, 16
    mov isr, osr
keep:
    push block
    set x, 1
last:
    pull block
    mov isr, ~osr
    jtab heard, 0, 4
low:
    set x, 16
    jmp last
four:                                   ; to, kind, turn, size are complete
    mov isr, osr
    mov x, osr
    and x, 0xF0F0
    setr matchm, 0x0F00
    setr matchv, 0x0600
    jmp match draw
    setr matchv, 0x0900
    jmp match fill
    setr matchv, 0x0100
    jmp match look
    setr matchv, 0x0C00
    jmp match note
    add x, 0x0900
note:
    add x, 0x0300
    setr matchv, 0
    jmp known
look:
    add x, 0x0304
    jmp known
fill:
    setr matchv, 0
draw:
    cfg crc_ctl bank=b
known:
    setr matchm, 0
    mov isr, x
    push block
    out null, 12
    out x, 4
    mov isr, x
    in null, 28
    mov x, isr
    add y, x                            ; bits 31:28 become 0 if "to" is the own id
    mov isr, null
    set x, 23
    jmp check
high:
    mov isr, null
    out x, 4
    in x, 4
    in osr, 4                           ; check value
    add y, 1
    sub x, 15
    jmp !x large
    jmp divide
large:
    out x, 4
    jmp !x divide
stop:
    jmp stop
divide:
    reduce 15424
    reduce 7712
    reduce 3856
    reduce 1928
    reduce 964
    reduce 482
    reduce 241
    wait 1 irq 7 timeout heardall
    set x, 240                          ; check of the reply
    sub x, y
    mov osr, x
    mov isr, null
    in osr, 4
    out null, 4
    in osr, 4
    in null, 24
    irq set 6
    push block
    jmp stop

heardall:
    jmp !y accept
    jmp stop
accept:
    irq set 1
    push block                          ; C
    pull block
    mov x, osr                          ; L
    pull block
    mov y, osr                          ; D
    pull block
    jmp !match nofill
    mov y, osr                          ; F
nofill:
    pull block                          ; H
    jmp !crc_ok simple
    mov isr, osr
    push block                          ; H again: V, C, H
    mov isr, y
    push block                          ; stock:limit
    pull block
    and y, 0xFFFF
    out x, 16                           ; want, OSR = floor
    sub x, y
    sub x, 1
    mov isr, ::x
    jtab all, 0, 1
all:
    jmp part
    add x, 1
    add x, y
    set y, 0x0304
    jmp book
part:
    mov x, osr
    sub x, y
    sub x, 1
    mov isr, ::x
    jtab some, 0, 1
some:
    jmp deny
    mov x, y
    set y, 0x0504
    jmp book
deny:
    set x, 0
    set y, 0x0A04
book:                                   ; X = moved, Y = verdict and size. Queue C, H, stock:limit
    mov isr, y
    push block
    again
    again
    pull block
    out null, 16
    mov y, osr
    jmp !match minus
    add y, x
    jmp plus
minus:
    sub y, x
plus:
    setr matchv, 1
    mov isr, y
    in x, 16
    mov osr, isr
    flip
    mov y, isr                          ; body. Queue verdict, C, H
    pull block
    mov x, osr
    again
    pull block
    mov isr, y
    mov y, osr
    add x, y
    mov y, isr
    jmp tail
simple:
    mov y, x
    mov x, osr
    pull block                          ; V is not needed
tail:                                   ; X = header, Y = body
    pull block                          ; C
    mov isr, x
    in null, 16
    jmp !match body
    irq set 1
    push block
    jmp sum
body:
    irq set 4
    irq set 1
    push block
    mov isr, y
    push block
sum:
    mov y, osr
    set x, 3
    irq set 7
each:
    pull block
    mov isr, ~osr
    jtab sent, 28, 4
sent:
    sled
    sub x, 18
    jmp !x half
    sub x, 40
    jmp !x divide
    add x, 63
    jmp each
half:
    set x, 23
    jmp !match each
    jmp divide
