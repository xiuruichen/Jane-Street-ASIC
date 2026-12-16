; Philips RC-5 receiver on a demodulated (active-low) IR receiver output, Manchester decoded in firmware.
;
; Instructions : 18 (of 256)
; Engines/pins : 1 engine. IR = P8 (ui_in[0]), idle high, IR on = low (a TSOP-style demodulator output).
; Protocol     : 14 bits S1 S2 T A4..A0 C5..C0, MSB first, each bit 1.778 ms. On the receiver output a 1 is
;                high then low and a 0 is low then high, so the first half of a bit is the bit value, and
;                every bit has a transition in its middle. The first falling edge is the middle of S1 (=1).
; Method       : mid-bit edge to mid-bit edge. 11 to 12 ticks (about 0.72 bit) after each middle edge the pin is tested
;                with JMP PIN: that is inside the first half of the next bit and after the boundary edge
;                between equal bits, so the level read is the next bit; then the program waits for the
;                middle edge of that bit (the opposite level), which resynchronises the sampling point on
;                every bit. The bit is shifted in after the edge, the 4 ticks of that bookkeeping count
;                into the 11.
; Host         : one RX word per frame, the 14 frame bits right-aligned (the same word as the transmit side).
; Timing       : tick = sixteenth bit = 111.1 us (div = fclk / 9000 = 6666.7). Tolerates about +-15 % bit time.
; Oracle       : sigrok-cli ir_rc5 (active-low) decodes the stimulus; the firmware words must equal its
;                address, command and toggle fields. Spec: Philips RC-5 (SB-Projects).
.define FCLK 60000000

.config {
    in_base=8 jmp_pin=8
    in_shift_right=0
    baud=9000 fclk=FCLK
}
.wrap_target
    wait 1 pin 0                    ; idle
    set x, 1
    in x, 1                         ; S1 = 1
    set y, 12                       ; the 13 other bits
    wait 0 pin 0                    ; middle of S1
    nop [3]
bit:
    nop [5]
    jmp pin one                     ; 11 to 12 ticks after the middle edge: first half of the next bit
    wait 1 pin 0                    ; a 0: low then high
    nop
    set x, 0
    jmp common
one:
    wait 0 pin 0                    ; a 1: high then low
    set x, 1
    jmp common
common:
    in x, 1
    jmp y-- bit
    push block
.wrap
