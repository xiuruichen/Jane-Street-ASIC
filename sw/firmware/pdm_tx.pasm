; PDM transmitter: a first-order sigma-delta modulator turning 15-bit samples into a 1-bit
; pulse-density stream (the format of MEMS microphones and class-D inputs).
;
; Instructions : 27 (of 256)
; Engines/pins : 1 engine. PDM clock = P13, PDM data = P14 (SET group P13..P14, clock is
;                SET bit 0, data SET bit 1). The receiver samples data on the rising edge.
; Protocol     : PDM clock 2.4 MHz (25 clks), one data bit per clock. acc += sample; if
;                acc >= 32768 the bit is 1 and acc -= 32768, else 0. So the density of ones
;                is sample / 32768. A new sample is taken every 50 clocks (48 kHz sample
;                rate); with none queued the previous sample is repeated (PULL NOBLOCK).
; Host         : one TX word per sample, 15-bit offset binary (0x4000 = mid scale).
; Timing       : tick = 1 clk (div = 1). One bit = 25 ticks: clock high 11, low 14. The
;                timer TMR counts the 1250 ticks of a sample period, and the sample refresh
;                path takes the same 5 ticks as the normal path, so the clock never jitters.
; Oracle       : self-oracle in the test: an independent windowed-average decimator
;                (the filter a PDM microphone interface uses) rebuilds the samples from the
;                recorded stream; sigrok has no PDM decoder.
.config {
    set_base=13 set_count=2
    div=1
}
    set pindirs, 3
    set pins, 0
    set x, 0                        ; x = sample
    set y, 0                        ; y = accumulator
    setr tmr, 0                     ; refresh at once
.wrap_target
chk:
    jmp tmr_z ns                    ; 5 ticks on both paths
    nop [3]
back:
    add y, x                        ; acc += sample
    mov osr, y                      ; keep it
    and y, 0x8000                   ; overflow bit
    jmp !y zero
    mov y, osr
    sub y, 0x8000                   ; acc -= 32768
    set pins, 2                     ; data 1, clock low
    set pins, 3 [10]                ; clock rises: high for 11 ticks
    set pins, 2                     ; clock falls
    nop                             ; pad: same 20 ticks as the zero path
.wrap
zero:
    mov y, osr
    set pins, 0
    nop                             ; pad: the clock rises at the same tick as on the one path
    set pins, 1 [10]
    set pins, 0
    jmp chk
ns:
    pull noblock                    ; new sample (or the old one again)
    mov x, osr
    setr tmr, 1250
    jmp back
