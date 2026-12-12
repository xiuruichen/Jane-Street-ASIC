; PWM input capture: measures the high time and the low time of every PWM period.
;
; Instructions : 13 (of 256)
; Engines/pins : 1 engine. PWM input = P8 (in_base and jmp_pin).
; Protocol     : synchronises to the first rising edge, then counts the high time and the low time of
;                every period back to back. Two RX words per period: the high count and the low
;                count, in microseconds.
; Host         : none (RX only). duty = high / (high + low), period = high + low (in us).
; Timing       : tick = 0.5 us (div 30); the counting loop is two instructions (add, jmp), so one
;                count is 1 us. The 3 instructions that push a result and start the next phase
;                are covered by starting the next count at 1, so there is no blind time; the
;                result is the true time to within +-1 us (edge seen up to one loop late, plus the
;                2-clk input synchronizer), up to 2^32 us.
; Oracle       : sigrok-cli pwm decoder on the stimulus (the duty and period it reports must equal
;                the programmed ones) and the stimulus' programmed high/low times.
; Spec         : generic PWM definition (duty cycle = high time / period); RC servo 1-2 ms in 20 ms.
.config {
    in_base=8
    jmp_pin=8
    div=30
}
    wait 0 pin 0                    ; start in the low phase
    wait 1 pin 0                    ; rising edge: a period starts
    set x, 1
.wrap_target
hi:
    add x, 1
    jmp pin hi
    mov isr, x
    push block                      ; high count
    set y, 1
lo:
    add y, 1
    jmp !pin lo
    mov isr, y
    push block                      ; low count
    set x, 1
.wrap
