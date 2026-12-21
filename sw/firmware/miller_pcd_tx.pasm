; ISO/IEC 14443-2 type A reader (PCD) to card transmitter: modified Miller coding at 106 kbit/s.
;
; Instructions : 25 (of 256)
; Engines/pins : 1 engine. Field modulation = P14 (uo_out[4]), side-set: high = carrier on, low = a pause (the 100 % ASK pauses).
; Protocol     : the carrier is paused for about 2.4 us to mark the bit cell edges of the modified Miller code. Sequence Z = pause at the
;                start of the bit cell, X = pause in the middle (a logic 1), Y = no pause. The frame is SOF (sequence Z), then every bit
;                LSB first as the host sends it: a 1 is X; a 0 is Y after a 1 and Z after a 0 or after the SOF. After the last bit the line
;                stays high (the end of communication is a 0 followed by Y: the host sends the 0 as the last bit).
; Host         : one word per symbol, bits 31:30 = 10 for the SOF, then 00 for a 0 and 01 for a 1, and 11 to end the frame. The host adds the parity bits (odd parity
;                after every byte of a standard frame; a short frame such as REQA has 7 bits and no parity).
; Timing       : bit cell 16 ticks, tick = 1/16 of the 9.44 us bit (baud 105937 = 13.56 MHz / 128): 35.4 clks at 60 MHz. The pause is
;                4 ticks = 2.36 us (the specification asks for at most 3 us), the mid-bit pause starts at tick 8 of the cell.
; Oracle       : sigrok-cli miller (106 kbit/s) decodes the bit string; an independent Miller encoder in the test gives the exact
;                times of every pause start, compared with the trace, and the pause widths are checked in microseconds.
.define FCLK 60000000

.side_set 1
.config {
    side_base=14
    baud=105937 ticks_per_bit=16 fclk=FCLK
    out_shift_right=0
    autopull=1 pull_thresh=2
}
    nop side 1                      ; carrier on
.wrap_target
cell:
    out y, 2 side 1                 ; t0: 0, 1, 2 (SOF) or 3 (end)
    jmp !y zero side 1              ; t1
    sub y, 1 side 1                 ; t2
    jmp !y one side 1               ; t3
    sub y, 1 side 1                 ; t4
    jmp !y sof side 1               ; t5
    jmp fin side 1                  ; t6: it was a 3
sof:
    nop side 0 [3]                  ; t7 to t10: sequence Z, the pause at the start of the SOF cell
    set x, 0 side 1                 ; t11: x = the previous bit (the SOF counts as a 0)
    nop side 1 [6]                  ; t12 to t18
    jmp cell side 1                 ; t19: the next out is 13 ticks after the SOF pause starts, its cell start 3 ticks later = 16
one:
    set x, 1 side 1                 ; t4: a 1 = sequence X, the pause at tick 8 of the cell (cell start = t3)
    nop side 1 [5]
    nop side 0 [3]                  ; the pause, t11 to t14
    jmp cell side 1                 ; t15
zero:
    jmp !x zz side 1                ; t2: after a 0 or the SOF: sequence Z
    set x, 0 side 1                 ; t3: after a 1: sequence Y, no pause
    nop side 1 [10]
    jmp cell side 1
zz:
    nop side 0 [3]                  ; t3 to t6: the pause at the start of the cell
    nop side 1 [7]
    jmp cell side 1
fin:
    nop side 1 [31]                 ; idle: the carrier stays on
    nop side 1 [31]
.wrap
