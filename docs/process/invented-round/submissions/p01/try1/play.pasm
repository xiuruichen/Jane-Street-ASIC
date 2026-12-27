; Castwalk player. P0-P2 lanes, P3 STEP, P8 TOOK. One tick = 2 clocks.
; Queue: one word per step: bits 2:0 position, bit 3 = no step, lanes only, message over.
; The number of steps with an edge is always even (home edge included), so STEP rests at 0 at the end.
.config { in_base=8 out_base=0 out_count=3 set_base=3 set_count=1 out_shift_right=true }
    set pins, 0
    mov pins, null
    set pindirs, 1
    mov pindirs, ~null
loop:
    pull block
    out pins, 3
    out x, 1
    jmp x-- over
    nop [29]                    ; setup
    set pins, 1
    wait 1 pin 0 [19]           ; hold
    pull block
    out pins, 3 [31]
    set pins, 0
    wait 0 pin 0 [19]
    jmp loop
over:
    irq set 0
    jmp loop
