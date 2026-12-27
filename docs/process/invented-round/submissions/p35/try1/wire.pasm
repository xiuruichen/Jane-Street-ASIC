; PLEDGE, wire engine (E0). P1 DQ, side P13 CK. One tick = 2 clocks, half a CK period = 30 ticks.
; Queue: blocks of 4 words: 3 words of up to three bytes, 9 bits each (byte, last flag), closed by a sentinel 1; then one word for E1.
; E1 commands it with flags: 1 = skip a block, 2 = send a block.
.side_set 1
.config { in_base=1 out_base=1 out_count=1 set_base=1 set_count=1 side_base=13
          in_shift_right=false out_shift_right=true }

.macro half s, d1, r, d2        ; next bit of stream r in the middle of the half period
    mov osr, \r side \s [\d1]
    out pins, 1 side \s
    mov \r, osr side \s [\d2]
.endm
.macro pulse
    half 0, 13, x, 14
    half 1, 13, y, 14
.endm
.macro take s, d, r             ; sample DQ into the raw byte and the nibble r, just before the edge
    mov isr, osr side \s [\d]
    in pins, 1 side \s
    mov osr, isr side \s
    mov isr, \r side \s
    in pins, 1 side \s
    mov \r, isr side \s [3]
.endm

    jmp send                    ; the host starts the engine with the ASK in the queue
skip:
    pull block
    pull block
    pull block
    pull block
idle:                           ; while TMR runs only blocks are skipped, so DQ stays free long enough
    wait 1 irq 1 timeout idle2
    jmp skip
idle2:
    wait 1 irq 2 timeout idle

send:
    set pins, 0                 ; bit 7 of every kind of ours is 0
    set pindirs, 1 [20]
word:
    pull block
    mov isr, osr
byte:
    mov osr, isr
    out y, 8
    out x, 1
    mov isr, osr                ; the rest of the word
    jmp !x more
    mov osr, ::y                ; last byte: E = 1, /E = 0, mark in bit 5 of Y
    out null, 24
    out x, 4
    or x, 16
    and y, 15
    or y, 32
    jmp go
more:
    mov osr, ::y
    out null, 24
    out x, 4
    and y, 15
    or y, 16 [2]
go:
    half 0, 0, x, 11
    half 1, 13, y, 14
    pulse
    pulse
    pulse
    half 0, 13, x, 14
    half 1, 13, y, 14
    jmp !y nextb                ; falling edge of the hinge
    setr tmr, 1250
    nop [17]
    set pindirs, 0
    pull block                  ; limits for E1
    mov isr, osr
    push block
    wait 1 pin 0 timeout silent
    nop [31]
    nop [31]
    setr tmr, 2880              ; runs out in the hinge of byte 10
rbyte:
    set x, 0
    set y, 0
    mov osr, null
    take 0, 12, x
    take 1, 20, y
    take 0, 20, x
    take 1, 20, y
    take 0, 20, x
    take 1, 20, y
    take 0, 20, x
    take 1, 20, y
    mov isr, osr side 0
    in x, 4 side 0
    mov osr, ::y side 0
    out null, 28 side 0
    out y, 4 side 0
    in y, 4 side 0 [22]
    in pins, 1 side 0
    nop side 1 [28]
    in pins, 1 side 1
    jtab hinge, 0, 2
hinge:
    jmp rend
    jmp cont
    jmp rend
    jmp rend
cont:
    jmp tmr_z ten
    mov x, isr
    xor x, 1
    mov isr, x
    in null, 14
    push block
    jmp rbyte
ten:
    setr tmr, 33
    jmp rend2
rend:
    setr tmr, 35
    mov x, isr
    xor x, 1                    ; status for E1: 0 goes on, 3 good end, others broken
    mov isr, x
rend2:
    in null, 14
    push block
    jmp idle
silent:
    mov isr, ~null
    push block
    jmp idle
nextb:
    mov x, isr
    sub x, 1
    jmp !x word
    jmp byte
