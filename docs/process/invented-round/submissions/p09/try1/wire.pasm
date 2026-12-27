; Cellarwalk, wire engine (E0). TOE P0, YA P1, YB P2, SLIP P3, RDY P4; HEEL P8, XA P9, XB P10. 1 tick = 2 ticks of the sheet.
; Queue (host): 0, then eight words for E1, which it gets after the message; then from E1 lanes << 1 per reply stride, 8 = end.
; To E1: the wires per message stride; the eight words; 8 per followed reply stride; last 16 stored, 17 answered, 18 lapse, 19 balk.
; Flags from E1: 1 stride judged, with it 2 reply, 3 stored, 4 balk. Flag 0: exchange over.
.config { in_base=8 out_base=0 out_count=5 set_base=0 set_count=5 push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro tell n
    set x, \n
    mov isr, x
    push block
.endm
.macro heel to                  ; wait until HEEL has the level Y
    jmp !y \@z
    wait 1 pin 0 timeout lapse
    jmp \to
\@z:
    wait 0 pin 0 timeout lapse
    jmp \to
.endm
    mov pins, null
    set pindirs, 0x1F
    pull block
    set pins, 0x10
    wait 1 pin 0
    set pins, 0
    set y, 1
stride:
    mov x, pins
    and x, 7
    mov isr, x
    push block
    wait 1 irq 1
    setr tmr, 0
    wait 0 irq 4 timeout balk
    mov pins, y
    wait 0 irq 2 timeout reply
    wait 0 irq 3 timeout stored
    setr tmr, 595
    xor y, 1
    heel stride
reply:
    set x, 7
hand:
    pull block
    mov isr, osr
    push block
    jmp x-- hand
next:                           ; Y = level of TOE
    pull block
    mov x, osr
    and x, 8
    jmp x-- answered
    mov x, osr
    or x, y
    mov pins, x
    mov x, osr
    xor y, 1
    or x, y [9]
    mov pins, x
    setr tmr, 595
    heel followed
followed:
    tell 8
    nop [24]
    jmp next
answered:
    set pins, 0
    tell 17
    jmp over
stored:
    tell 16
    jmp over
lapse:
    set pins, 8
    tell 18
    jmp slip
balk:
    set pins, 8
    tell 19
slip:
    mov x, pins
    and x, 7
    jmp x-- slip
    setr tmr, 92
    wait 1 irq 7 timeout down
down:
    set pins, 0
over:
    nop [8]
    irq set 0
stop:
    jmp stop
