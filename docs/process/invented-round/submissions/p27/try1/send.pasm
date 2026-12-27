; MOORLINE sender. LEFT P0, RIGHT P1, WAKE P2.
; Stream, 30 bits per word, lowest bit first: 3 bits go, 9 bits number of steps - 1, 3 bits number of further frames,
; then for each frame 3 bits (LEFT, RIGHT, WAKE = 1) for each of the two edges of the start mark and for each step.
.config { out_base=0 out_count=3 set_base=0 set_count=3 autopull=true pull_thresh=30 out_shift_right=true }
    mov pins, null
    mov pindirs, ~null
    mov osr, null
    out null, 32
    out x, 3                    ; go
    set pins, 4 [29]
    nop [29]
    nop [29]
    nop [29]
    nop [27]
    out y, 9
    mov isr, y
    out x, 3
frame:
    out pins, 3 [23]            ; LEFT rises
    nop [23]
    out pins, 3 [23]            ; RIGHT rises
    nop [23]
    nop [22]
    jmp step
step:
    out pins, 3 [22]
    jmp y-- step
    nop [23]                    ; the last step was 24 ago
    nop [23]
    set pins, 4 [23]            ; homing
    nop [22]
    jmp !x last
    nop [23]
    nop [23]
    nop [23]
    nop [23]
    nop [23]
    nop [23]
    nop [23]
    nop [23]
    nop [23]
    nop [20]
    mov y, isr
    set x, 0
    jmp frame
last:
    set pins, 0
    set x, 7
rest:
    jmp x-- rest [29]
    irq set 0
stop:
    jmp stop
