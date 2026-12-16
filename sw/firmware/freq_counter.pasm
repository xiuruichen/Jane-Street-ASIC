; Frequency counter: counts rising edges of P8 in fixed gate windows.
;
; Instructions : 7 (of 256)
; Engines/pins : 1 engine. Signal input = P8 (in_base).
; Protocol     : each gate lasts GATE ticks (TMR timeout of a WAIT EDGE loop); the number of rising
;                edges seen in the gate is pushed. frequency = count / gate time. Gates follow each
;                other with 2 ticks between them (TMR reload and push), edges in that gap are lost.
; Host         : none (RX only): one word per gate.
; Timing       : tick = DIV clks (default 1 = 16.67 ns; DIV 2 needs GATE 30000 and counts up to 5 MHz), GATE = 60000 ticks = exactly 1.000 ms (a gate is
;                GATE + 6 ticks including the reload and the push, 1.0001 ms). The counting loop
;                takes 3 ticks per edge (WAIT, ADD, JMP), so a rising edge is only seen if the
;                previous one was at least 3 ticks earlier: inputs up to 10 MHz at 50 % duty
;                (period 6 ticks) count exactly; faster inputs miss edges.
; Oracle       : sigrok-cli counter decoder on the stimulus (rising edges in the gate window) +
;                the programmed frequency.
; Spec         : edge counting over a fixed gate (generic frequency counter); no standard.
.define DIV 1                   ; clks per tick (2 for the divider-2 fallback; then build with GATE=30000)
.define GATE 60000
.config {
    in_base=8
    div=DIV
}
.wrap_target
    set x, 0
    setr tmr, GATE
count:
    wait 1 edge rising timeout done ; rising edge or end of the gate
    add x, 1
    jmp count
done:
    mov isr, x
    push block
.wrap
