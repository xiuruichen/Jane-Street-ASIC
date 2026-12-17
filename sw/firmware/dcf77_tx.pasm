; DCF77 time-signal generator: one second mark per host word.
;
; Instructions : 24 (of 256)
; Engines/pins : 1 engine. Output PIN = P14 (SET PINS), idle low. A high level is the second mark (the decoded
;                form of the amplitude-reduced carrier; no 77.5 kHz carrier is generated).
; Protocol     : DCF77, one mark per second. The mark lasts 100 ms for a 0 and 200 ms for a 1. Second 59 of every
;                minute has no mark (the minute marker, a pause of 2 s between two marks). The 59 bits per minute
;                carry start of minute (0), weather bits, call, CET/CEST, start of time (1), BCD minute, hour, day,
;                weekday, month, year with even parity bits.
; Host         : one TX word per second: 0 = a 100 ms mark, 1 = a 200 ms mark, 2 = no mark (second 59). The host
;                builds the minute from the date. Preload the ring: an empty ring stops the signal.
; Timing       : tick = 1 ms (div = fclk / 1000 = 60000 clks, inside the 16-bit divider); every second is exactly
;                1000 ticks, the marks exactly 100 and 200 ticks.
; Oracle       : sigrok-cli dcf77 decodes minute, hour, day, weekday, month, year and the three parity bits. The
;                test runs on a 10 kHz pretend clock (the divider scales, the instruction stream is the same) and
;                writes the VCD with the same clock, so sigrok sees the real timing.
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    div=FCLK / 1000
}
.macro ms n
    set x, \n - 2
\@l:
    jmp x-- \@l
.endm
    set pindirs, 1
    set pins, 0
.wrap_target
top:
    pull block
    mov x, osr
    jmp !x b0
    sub x, 1
    jmp !x b1
    ms 994                          ; second 59: no mark, 1000 ticks in all
    jmp top
b0:
    nop [1]                         ; both marks start 6 ticks into the second
    set pins, 1
    ms 99                           ; mark 100 ticks
    set pins, 0
    ms 893
    jmp top
b1:
    set pins, 1
    ms 199                          ; mark 200 ticks
    set pins, 0
    ms 794
.wrap
