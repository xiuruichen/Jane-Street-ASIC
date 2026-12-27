; HOPLINE edge player. P0 = P, P1 = Q. One tick = 2 clocks.
; Queue, one word per edge: bits 1:0 levels from now on, bit 2 last, bits 31:3 wait = (gap - 14) / 2 loops.
; The host fills the queue while the engine is halted, so a frame never runs dry.
.config { out_base=0 out_count=2 set_base=0 set_count=2 out_shift_right=true }
    set pins, 0
    set pindirs, 3
next:
    pull block
    out pins, 2
    out y, 1
    out x, 29
gap:
    jmp x-- gap
    jmp y-- over
    jmp next
over:
    irq set 0
    jmp next
