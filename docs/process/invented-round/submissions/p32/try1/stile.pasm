; STILE receiver. P0-P2 lanes, P3 ASK, P13 RDY, P14 SLIP, P15 GOT. One tick = 2 clocks.
; Queue: patience in loops of 2 ticks. Every acknowledged step gives one word, the raw lanes.
; Flags: 0 exchange over, 1 (set before) it was broken off.
.define RDY 1
.define SLIP 2
.define GOT 4
.config { in_base=0 jmp_pin=3 set_base=13 set_count=3 in_shift_right=false }

.macro take lvl                 ; X = raw lanes
    in pins, 3
    mov x, isr
    push block
    set pins, \lvl
.endm
.macro rise
    mov x, y
\@l:
    jmp pin \@g
    jmp x-- \@l
    jmp broken0
\@g:
.endm
.macro fall
    mov x, y
\@l:
    jmp !pin \@g
    jmp x-- \@l
    jmp broken1
\@g:
.endm

    set pins, 0
    set pindirs, 7
next:
    pull block
    mov y, osr
    set pins, RDY
    wait 1 pin 3
bytes:                          ; two bytes a round
    take GOT
    fall
    take 0
    rise
    take GOT
    and x, 4
    jmp !x even
    fall                        ; landing step
    take 0
    jmp done
even:
    fall
    take 0
    rise
    take GOT
    fall
    take 0
    and x, 4                    ; inverted
    jmp !x done
    rise
    jmp bytes
broken1:
    set pins, SLIP+GOT [15]
broken0:
    set pins, SLIP
    set x, 65
hold:
    jmp x-- hold [1]
    set pins, 0
    wait 0 pin 3
    irq set 1
done:
    irq set 0
    jmp next
