; IR NEC receiver on a demodulated (active-low) IR receiver output.
;
; Instructions : 22 (of 256)
; Engines/pins : 1 engine. IR = PIN (default P8 = ui_in[0]), idle high, burst = low
;                (a TSOP-style demodulator output).
; Protocol     : NEC: leader burst 9 ms + space 4.5 ms (normal frame) or 2.25 ms
;                (repeat code), then 32 bits LSB first, each a 562.5 us burst plus
;                a 562.5 us (0) or 1687.5 us (1) space, then a stop burst.
; Method       : WAIT with a TMR timeout does the classification: after a burst
;                ends, TMR is loaded with the decision threshold and the wait for
;                the next burst start either sees the edge first (short space, bit
;                0 / repeat) or times out (long space, bit 1 / normal leader).
; Host         : one RX word per frame: ISR = addr | ~addr << 8 | cmd << 16 |
;                ~cmd << 24 (LSB-first, first bit in bit 0). A repeat code pushes
;                0xFFFFFFFF (cannot be a valid frame: addr and ~addr differ).
; Timing       : tick = 25 us (div = fclk / 40000). Thresholds: leader burst
;                > 6 ms (240 ticks), repeat vs normal at 3.2 ms (128 ticks), bit
;                0/1 at 1.125 ms (45 ticks). Works for any IR pulse train within
;                about -25 % to +30 % of the nominal NEC timing (the normal leader space
;                is 4.5 ms: 3.375 ms at -25 % is above the 3.2 ms threshold). A short burst that is not
;                a leader is ignored (stop bit, noise).
; Oracle       : stimulus validated by sigrok-cli ir_nec, firmware words checked.
;                Spec: NEC IR transmission protocol.
.define PIN 8
.define FCLK 60000000

.config {
    in_base=PIN
    in_shift_right=1
    baud=40000 fclk=FCLK
}
.wrap_target
idle:
    wait 0 pin 0                    ; a burst starts
    setr tmr, 240
    wait 1 pin 0 timeout lead       ; still low after 6 ms: this is a leader
    jmp idle                        ; short burst: stop bit or noise
lead:
    wait 1 pin 0                    ; the leader burst ends
    setr tmr, 128
    wait 0 pin 0 timeout full       ; next burst within 3.4 ms: repeat code
    mov isr, ~null
    push block
    jmp idle
full:
    wait 0 pin 0                    ; first bit burst starts
    set y, 31
bitloop:
    wait 1 pin 0                    ; burst ends
    setr tmr, 45
    wait 0 pin 0 timeout one        ; next burst within 1.125 ms: a 0
    set x, 0
    jmp got
one:
    wait 0 pin 0                    ; long space: a 1
    set x, 1
got:
    in x, 1
    jmp y-- bitloop
    push block
.wrap
