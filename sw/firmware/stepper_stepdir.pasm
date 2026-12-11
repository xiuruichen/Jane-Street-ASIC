; Stepper motor STEP/DIR pulse generator with a linear acceleration ramp.
;
; Instructions : 34 (of 256)
; Engines/pins : 1 engine. DIR = P13 (SET bit 0), STEP = P14 (SET bit 1), SET group
;                P13..P14.
; Protocol     : STEP/DIR driver interface: DIR set before the first pulse, one STEP
;                rising edge per step.
; Host         : TX word = steps (bits 14:0, at least 1) | dir << 15. The firmware
;                accelerates from START us per step by RAMP us per step until CRUISE
;                (START - n * RAMP must hit CRUISE exactly: the stop test is an XOR
;                equality), cruises, and does not decelerate.
; Timing       : tick = 1 us (div = fclk / 1e6). STEP high 4 us. Step interval = the
;                programmed value + 11 ticks of loop overhead (14 while ramping).
; Oracle       : sigrok-cli stepper_motor (position from STEP/DIR edges).
.define FCLK 60000000
.define START 2000
.define CRUISE 400
.define RAMP 100

.config {
    set_base=13 set_count=2
    baud=1000000 fclk=FCLK
}
.macro steps dir                    ; one move with DIR = \dir
    set y, START
    mov isr, y
\@l:
    set pins, \dir | 2 [3]          ; STEP high
    set pins, \dir
    mov y, isr
\@d:
    jmp y-- \@d                     ; interval
    mov y, isr
    xor y, CRUISE
    jmp !y \@n                      ; at cruise speed: no more ramping
    mov y, isr
    sub y, RAMP
    mov isr, y
\@n:
    jmp x-- \@l
.endm
    set pins, 0
    set pindirs, 3
.wrap_target
    pull block
    out x, 15                       ; steps
    sub x, 1
    out y, 1                        ; direction
    jmp !y fwd
    steps 1
    jmp done
fwd:
    steps 0
done:
.wrap
