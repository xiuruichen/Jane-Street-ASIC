; IRIG-B time code transmitter, DC level shift (IRIG 200-04 signal B004): one frame per second.
;
; Instructions : 27 (of 256)
; Engines/pins : 1 engine. P14 = the code as a logic level, high = pulse.
; Protocol     : 100 pulses per frame, one every 10 ms. A zero is high for 2 ms, a one for 5 ms, a marker for
;                8 ms. Markers are at index 0 (reference), 9, 19, ..., 99. The rising edge of the marker at
;                index 0 is the start of the second.
; Host         : three words per frame hold the 89 pulses that are not markers, first pulse in bit 0 of the
;                first word. The pulse with index i is bit i - 1 - i/10 (integer division) of this string.
;                The upper 7 bits of the third word are ignored. The host fills in:
;                seconds 1-4, 6-8; minutes 10-13, 15-17; hours 20-23, 25-26; day of year 30-33, 35-38, 40-41;
;                year 50-53, 55-58 (all BCD, least significant bit first); seconds of the day in binary 80-88,
;                90-97. The control functions (60-68, 70-78) and the unused positions must be zero if not used.
; Timing       : tick = 0.25 ms (15000 clk). Frames whose words are queued follow each other without a gap. If
;                they come late, the line stays low until they arrive. The first frame starts when its first
;                word arrives: the program has no input for an external 1 pulse per second.
; Sources      : IRIG Standard 200-04, read: sections 3.2 and 6.3, tables 3-3, 6-2, 6-5 to 6-7. Table 3-3 gives
;                51-54 and 56-59 for the year, but 59 is a marker; tables 6-2 and 6-6 give 50-53 and 55-58.
; Oracle       : sw/tests/test_fw_irigb.py, a decoder in Python that sees only the pin.
.define PIN 14
.define TICK_CLKS 15000

.config {
    set_base=PIN set_count=1
    out_shift_right=1 pull_thresh=32
    div=TICK_CLKS
}
    set pins, 0
    set pindirs, 1
frame:
    pull block
    set pins, 1 [28]                ; marker at index 0: 32 ticks
    set x, 9                        ; markers at 9, 19, ..., 89 still to come
    mov isr, x
    set y, 7                        ; 8 data pulses before the next marker
data:
    set pins, 0 [4]                 ; the line is low for 8 ticks after a marker, 3 of them in the loop below
pulse:
    pull ifempty block
    out x, 1
    jmp !x zero
    set pins, 1 [19]                ; one: 20 ticks high, 20 low
    set pins, 0 [14]
    jmp next
zero:
    set pins, 1 [7]                 ; zero: 8 ticks high, 32 low
    set pins, 0 [27]
next:
    jmp y-- pulse
    nop [2]
    set pins, 1 [26]                ; marker: 32 ticks
    mov x, isr
    jmp x-- more
    nop [2]                         ; marker at index 99
    set pins, 0 [5]
    jmp frame
more:
    mov isr, x
    set y, 8                        ; 9 data pulses before the next marker
    jmp data
