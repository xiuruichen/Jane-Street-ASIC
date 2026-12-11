; Sony SIRC-12 infrared transmitter (demodulated level, no 40 kHz carrier).
;
; Instructions : 43 (of 256)
; Engines/pins : 1 engine. Output PIN (default P14) via side-set, active-high "IR on".
; Timing       : tick = 600 us; start burst 2400 us + 600 us space; bit 0 = 600 us on + 600 us off, bit 1 = 1200 us on + 600 us off; frame start to start 45 ms.
; Oracle       : independent pulse-width decoder written from the SB-Projects SIRC spec (sigrok has no SIRC decoder), test_fw_sirc.py
; Spec         : Sony SIRC 12-bit (SB-Projects)
;
; Protocol : start mark 4 units, space 1, then 12 bits LSB first: 7 command bits then
;            5 address bits, each a mark of 1 (0) or 2 (1) units followed by a space of
;            1 unit. A unit is 600 us. Frames repeat every 45 ms (the firmware holds the
;            frame period with TMR). The 40 kHz carrier is not generated.
; Host     : one TX word per frame: command | address << 7 (12 bits, right-aligned).
; Config   : tick = one unit = FCLK * 600 us. FCLK scales time for fast tests.
.define PIN 14
.define FCLK 60000000
.side_set 1

.config {
    side_base=PIN
    out_shift_right=1
    div=FCLK / 10000 * 6
}

.macro sbit
    out x, 1 side 0             ; the space of the previous mark, and fetch this bit
    jmp !x \@z side 1           ; mark unit 1; a 0 jumps straight to the next space
    nop side 1                  ; mark unit 2 of a 1
\@z:
.endm

.wrap_target
    pull block side 0
    setr tmr, 71 side 0
    nop side 1 [3]              ; start mark, 4 units
    sbit                        ; the first "space" is the start space
    sbit
    sbit
    sbit
    sbit
    sbit
    sbit
    sbit
    sbit
    sbit
    sbit
    sbit
    nop side 0                  ; space after the last mark
wait:
    jmp tmr_z fin side 0
    jmp wait side 0
fin:
    nop side 0
.wrap
