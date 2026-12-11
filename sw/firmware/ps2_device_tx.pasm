; PS/2 device (keyboard side): transmits bytes to the host.
;
; Instructions : 62 (of 256)
; Engines/pins : 1 engine. CLK = P0 (SET group), DATA = P1 (OUT group). Both are
;                open drain: PINDIRS = 1 pulls the line low (pin value is 0),
;                PINDIRS = 0 releases it to the pull-up.
; Protocol     : each byte is 11 bits: start 0, 8 data LSB first, odd parity, stop 1.
;                The device generates the clock: 80 us period (12.5 kHz), low 40 us,
;                high 40 us; data changes 20 us before the falling clock edge and
;                is held 20 us after the rising edge (spec: 5 to 25 us).
; Config       : tick = 5 us (div = fclk / 200000). Every bit slot is 16 ticks.
; Host         : one TX word per byte (low 8 bits). The firmware computes parity.
; Timing       : clock period 80 us, 12.5 kHz (spec 10 to 16.7 kHz); between bytes
;                the line is idle for a few ticks plus the pull time of the host.
; Oracle       : sigrok-cli ps2 (device to host frames). Spec: PS/2 interface
;                (Chapweske / IBM PS/2 hardware technical reference).
.define FCLK 60000000

.config {
    set_base=0 set_count=1          ; clock
    out_base=1 out_count=1          ; data
    baud=200000 fclk=FCLK
    out_shift_right=1
}
.macro core                         ; send y: data, clock low 40 us, clock high; 14 ticks
    mov pindirs, ~y [3]             ; data valid 4 ticks (20 us) before the falling edge
    set pindirs, 1 [7]              ; clock low 8 ticks = 40 us
    set pindirs, 0 [1]              ; clock released (rising edge)
.endm
.macro dbit                         ; one data bit, 16 ticks per bit slot
    out y, 1
    xor x, y
    core
.endm
    set pins, 0                     ; both pin values low: PINDIRS alone decides
    mov pins, null
    set pindirs, 0
.wrap_target
    pull block
    set x, 1                        ; odd parity: start from 1
    set y, 0                        ; start bit
    nop
    core
    dbit
    dbit
    dbit
    dbit
    dbit
    dbit
    dbit
    dbit
    mov y, x                        ; parity bit
    nop
    core
    set y, 1                        ; stop bit
    nop
    core
    nop [31]                        ; inter-byte gap
    nop [31]
.wrap
