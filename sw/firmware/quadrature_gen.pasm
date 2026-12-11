; Quadrature encoder signal generator (A/B Gray code) for testing motor control loops.
;
; Instructions : 18 (of 256)
; Engines/pins : 1 engine. A = P13 (SET bit 0), B = P14 (SET bit 1).
; Protocol     : A/B in Gray code 00 01 11 10 (forward) or the reverse order. One
;                electrical cycle = 4 counts.
; Host         : TX word = cycles (bits 14:0) | dir << 15 (1 = reverse). Back-to-back
;                words continue with no glitch.
; Timing       : tick = 10 us (div = fclk / 100000); one count = 4 ticks (40 us,
;                25 kcount/s), so a cycle is 160 us.
; Oracle       : sigrok-cli graycode (increment direction and count).
.define FCLK 60000000

.config {
    set_base=13 set_count=2
    baud=100000 fclk=FCLK
}
    set pins, 0
    set pindirs, 3
.wrap_target
    pull block
    out x, 15                       ; cycles (at least 1)
    sub x, 1
    out y, 1                        ; direction
    jmp !y fwd
rev:
    set pins, 2 [3]
    set pins, 3 [3]
    set pins, 1 [3]
    set pins, 0 [2]
    jmp x-- rev
    jmp done
fwd:
    set pins, 1 [3]
    set pins, 3 [3]
    set pins, 2 [3]
    set pins, 0 [2]
    jmp x-- fwd
done:
.wrap
