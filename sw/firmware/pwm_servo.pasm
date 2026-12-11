; Servo / PWM generator: 50 Hz frame, pulse width set from the host in microseconds.
;
; Instructions : 12 (of 256)
; Engines/pins : 1 engine. PWM out = PIN (default P14), SET group.
; Protocol     : 20 ms frame, the output is high for W microseconds (RC servo: 1000 to
;                2000, centre 1500; any value 1..19999 works as general PWM).
; Host         : TX word = pulse width in us. A frame without a new word repeats the
;                last width (non-blocking PULL keeps X); the power-on width is 1500.
; Timing       : tick = 1 us (div = fclk / 1e6). High time = W + 3 ticks, frame =
;                20008 ticks (0.04 % over 20 ms, from the loop and setup instructions).
; Oracle       : sigrok-cli pwm (duty cycle and period annotations).
;                Spec: standard RC servo PWM (50 Hz, 1 to 2 ms).
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    baud=1000000 fclk=FCLK
}
    set pins, 0
    set pindirs, 1
    set x, 1500
.wrap_target
    pull noblock                    ; OSR = new width, or X if none queued
    mov x, osr
    set pins, 1
    mov y, x
hi:
    jmp y-- hi                      ; W + 1 ticks high
    set pins, 0
    set y, 19999
    sub y, x                        ; low time = 20000 - W
lo:
    jmp y-- lo
.wrap
