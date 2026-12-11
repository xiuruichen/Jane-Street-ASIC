; IR NEC transmitter, 38 kHz carrier, LED drive on a side-set pin.
;
; Instructions : 31 (of 256)
; Engines/pins : 1 engine. LED = PIN (default P14) via side-set, active high.
; Protocol     : 9 ms burst + 4.5 ms space, then 32 bits LSB first
;                (addr, ~addr, cmd, ~cmd), each = 562.5 us burst + space of
;                562.5 us (0) or 1687.5 us (1), then a final burst (stop bit).
;                Carrier 38 kHz, 50 % duty. 21 carrier periods per 562 us burst.
; Host         : one TX word per frame: addr | cmd << 8. The firmware builds the
;                inverted bytes itself (MOV ~).
; Timing       : tick = carrier period / 8 (div = fclk / (38000 * 8) = 197.37 clks).
;                Burst/space units are one carrier period (8 ticks = 26.3 us):
;                burst 21 (552.6 us), 0-space 21, 1-space 64 (1684 us),
;                leader 342 (9.0 ms) + 171 (4.5 ms). Timing limits: every pulse
;                is within 2 % of the NEC spec (checked by the sigrok ir_nec
;                decoder, which allows +-5 %). FCLK scales time for fast tests
;                (the sigrok VCD time base is scaled by the same factor).
; Oracle       : sigrok-cli ir_nec (cd_freq=38000, active-high). Spec: NEC IR
;                transmission protocol (NEC uPD6121 datasheet; Altium/SB-Projects).
.define PIN 14
.define FCLK 60000000
.side_set 1

.config {
    side_base=PIN
    in_shift_right=1 out_shift_right=1
    baud=38000 fclk=FCLK ticks_per_bit=8
}

.macro mark n                   ; carrier burst, n periods
    set x, \n - 1
\@m:
    nop side 1 [3]
    jmp x-- \@m side 0 [3]
.endm

.macro space n                  ; LED off, n carrier periods
    set x, \n - 1
\@s:
    jmp x-- \@s side 0 [7]
.endm

.wrap_target
    pull block                  ; OSR = addr | cmd << 8
    out x, 8                    ; build ISR = addr, ~addr, cmd, ~cmd (addr in ISR[7:0])
    in x, 8
    mov y, ~x
    in y, 8
    out x, 8
    in x, 8
    mov y, ~x
    in y, 8
    mov osr, isr                ; 32 wire bits, first bit = bit 0
    mark 342                    ; leader
    space 171
    set y, 31
bit:
    mark 21
    out x, 1
    jmp !x zero
    space 64                    ; a 1
    jmp y-- bit
    jmp stop
zero:
    space 21                    ; a 0
    jmp y-- bit
stop:
    mark 21                     ; stop bit
.wrap
