; TLC5620 quad 8-bit DAC: 11-bit serial frame, LOAD latch, optional LDAC update.
;
; Instructions : 17 (of 256)
; Engines/pins : 1 engine. CLK = P0 (side-set), DATA = P1 (OUT PINS), LOAD = P2, LDAC = P3
;                (SET PINS, both idle high).
; Protocol     : 11 bits MSB first: A1 A0 (DAC select), RNG (gain x1 / x2), D7..D0. DATA is
;                clocked in on the falling CLK edge, a low pulse on LOAD after the 11th falling
;                edge latches the register, a low pulse on LDAC transfers the register to the
;                DAC output.
; Host         : TX word bits 10:0 = the frame, bit 11 = pulse LDAC after the LOAD pulse.
; Timing       : tick = 1 us (div 60), CLK 500 kHz (high 1 us then low 1 us per bit); DATA
;                changes on the rising CLK edge, a full tick before the falling edge that
;                samples it; LOAD low 2 us, LDAC low 2 us.
; Oracle       : sigrok-cli tlc5620 decoder (DAC select, gain, value, register write, voltage
;                update) on the clk/data/load/ldac pins.
; Spec         : Texas Instruments TLC5620 datasheet (SLAS195), serial interface.
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=2 set_count=2
    div=60
    out_shift_right=0
}
    set pins, 3 side 0              ; LOAD and LDAC high
    set pindirs, 3 side 0
    mov osr, ~null side 0
    out pindirs, 1 side 0
.wrap_target
    pull block side 0
    mov y, osr side 0
    and y, 0x800 side 0             ; y != 0: pulse LDAC after the frame
    out null, 21 side 0             ; 11 frame bits to the top
    set x, 10 side 0
bit:
    out pins, 1 side 1             ; DATA changes with CLK rising
    jmp x-- bit side 0              ; CLK falling samples it
    set pins, 2 side 0 [1]          ; LOAD low (LDAC high)
    set pins, 3 side 0
    jmp !y done side 0
    set pins, 1 side 0 [1]          ; LDAC low (LOAD high)
    set pins, 3 side 0
done:
    nop side 0
.wrap
