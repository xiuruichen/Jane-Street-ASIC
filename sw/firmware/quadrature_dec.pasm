; Quadrature encoder decoder: x4 position counting from A and B with a jump table on the state history.
;
; Instructions : 29 (of 256)
; Engines/pins : 1 engine. A = P8 (ui_in[0]), B = P9 (ui_in[1]), inputs.
; Protocol     : two square waves 90 degrees apart. Clockwise (A leads B) walks the states AB = 00, 10, 11, 01, 00 (as
;                B<<1|A: 0, 1, 3, 2, 0); counter-clockwise walks them backwards. Every valid edge is one count (x4 decoding).
; Method       : every sample shifts the two pin bits into the ISR (left shift), so ISR[3:2] is the previous state and
;                ISR[1:0] the new one; JTAB on those four bits dispatches into a 16 entry table: no change, +1, -1, or an
;                invalid jump of two states (an edge was missed), which is dropped and counted in Y. A count is pushed as the
;                running position (signed 32 bit, two's complement).
; Host         : one RX word per counted edge: the position after that edge.
; Timing       : sample every 3 ticks (IN, JTAB, JMP), tick = 30 clks = 0.5 us, so a sample every 1.5 us (667 kHz); the
;                fastest quadrature signal it follows is 4 edges per 10 us (100 kHz cycle, 400 kHz count rate).
; Oracle       : an ideal counter in the test (position = number of valid Gray steps, sign by direction) computed from the
;                stimulus; the firmware words are compared with the running position after every step.
.define DIV 30

.config {
    in_base=8
    in_shift_right=0
    div=DIV
}
    set x, 0
    in pins, 2                      ; the first previous state
.wrap_target
loop:
    in pins, 2
    jtab tbl, 0, 4
tbl:
    jmp loop                        ; 0 -> 0
    jmp fwd                         ; 0 -> 1
    jmp bwd                         ; 0 -> 2
    jmp err                         ; 0 -> 3
    jmp bwd                         ; 1 -> 0
    jmp loop                        ; 1 -> 1
    jmp err                         ; 1 -> 2
    jmp fwd                         ; 1 -> 3
    jmp fwd                         ; 2 -> 0
    jmp err                         ; 2 -> 1
    jmp loop                        ; 2 -> 2
    jmp bwd                         ; 2 -> 3
    jmp err                         ; 3 -> 0
    jmp bwd                         ; 3 -> 1
    jmp fwd                         ; 3 -> 2
    jmp loop                        ; 3 -> 3
fwd:
    add x, 1
    jmp report
bwd:
    sub x, 1
report:
    mov isr, x
    push block
    jmp resync
err:
    add y, 1                        ; an edge was missed: count it, no position change
resync:
    mov isr, null
    in pins, 2                      ; the new state becomes the previous one
.wrap
