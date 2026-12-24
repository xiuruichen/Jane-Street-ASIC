; ARINC 429 transmitter: one 32-bit word, BPRZ on a differential pair (Data A = P14, Data B = P15).
;
; Instructions : 67 (of 256)
; Engines/pins : 1 engine. P14 = Data A, P15 = Data B (OUT group, 2 pins). Pair (A,B):
;                (1,0) = logic 1 (positive), (0,1) = logic 0 (negative), (0,0) = null.
; Protocol     : high speed 100 kbit/s. Bit = 10 us: 5 us pulse then 5 us null. Word = 32 bits
;                in wire order (bit 1 first). Gap of 4 bit times (40 us) after the last bit.
; Host         : the host pushes the word as 64 bits: for each wire bit b, the pair (1-b, b),
;                MSB first, 16 pairs per 32-bit push (2 pushes per word). The pair order is what
;                one `out pins,2` needs (B first, then A). autopull refills the OSR per word.
;                Parity (odd over all 32 wire bits) and the label/SDI/data/SSM layout are the
;                host's job; the program only times the symbols.
; Timing       : tick = 5 us (baud=200000 at 60 MHz = 300 clks). One tick per pulse, one per
;                null, and the gap is one 8-tick instruction. Word period = 72 ticks = 360 us.
; Oracle       : Python BPRZ decoder written from ARINC 429 (test_fw_arinc429.py).
;                Spec: ARINC 429 (Mark 33) bit-timing and BPRZ sections. Not checked against
;                the primary text (paywalled); see the test docstring.
.define FCLK 60000000

.config {
    out_base=14 out_count=2
    set_base=14 set_count=2
    out_shift_right=0
    autopull=true pull_thresh=32
    baud=200000 fclk=FCLK
}
    set pindirs, 3
    set pins, 0
.wrap_target
    out pins, 2                     ; wire bit 1 pulse
    set pins, 0                     ; wire bit 1 null
    out pins, 2                     ; wire bit 2 pulse
    set pins, 0                     ; wire bit 2 null
    out pins, 2                     ; wire bit 3 pulse
    set pins, 0                     ; wire bit 3 null
    out pins, 2                     ; wire bit 4 pulse
    set pins, 0                     ; wire bit 4 null
    out pins, 2                     ; wire bit 5 pulse
    set pins, 0                     ; wire bit 5 null
    out pins, 2                     ; wire bit 6 pulse
    set pins, 0                     ; wire bit 6 null
    out pins, 2                     ; wire bit 7 pulse
    set pins, 0                     ; wire bit 7 null
    out pins, 2                     ; wire bit 8 pulse
    set pins, 0                     ; wire bit 8 null
    out pins, 2                     ; wire bit 9 pulse
    set pins, 0                     ; wire bit 9 null
    out pins, 2                     ; wire bit 10 pulse
    set pins, 0                     ; wire bit 10 null
    out pins, 2                     ; wire bit 11 pulse
    set pins, 0                     ; wire bit 11 null
    out pins, 2                     ; wire bit 12 pulse
    set pins, 0                     ; wire bit 12 null
    out pins, 2                     ; wire bit 13 pulse
    set pins, 0                     ; wire bit 13 null
    out pins, 2                     ; wire bit 14 pulse
    set pins, 0                     ; wire bit 14 null
    out pins, 2                     ; wire bit 15 pulse
    set pins, 0                     ; wire bit 15 null
    out pins, 2                     ; wire bit 16 pulse
    set pins, 0                     ; wire bit 16 null
    out pins, 2                     ; wire bit 17 pulse
    set pins, 0                     ; wire bit 17 null
    out pins, 2                     ; wire bit 18 pulse
    set pins, 0                     ; wire bit 18 null
    out pins, 2                     ; wire bit 19 pulse
    set pins, 0                     ; wire bit 19 null
    out pins, 2                     ; wire bit 20 pulse
    set pins, 0                     ; wire bit 20 null
    out pins, 2                     ; wire bit 21 pulse
    set pins, 0                     ; wire bit 21 null
    out pins, 2                     ; wire bit 22 pulse
    set pins, 0                     ; wire bit 22 null
    out pins, 2                     ; wire bit 23 pulse
    set pins, 0                     ; wire bit 23 null
    out pins, 2                     ; wire bit 24 pulse
    set pins, 0                     ; wire bit 24 null
    out pins, 2                     ; wire bit 25 pulse
    set pins, 0                     ; wire bit 25 null
    out pins, 2                     ; wire bit 26 pulse
    set pins, 0                     ; wire bit 26 null
    out pins, 2                     ; wire bit 27 pulse
    set pins, 0                     ; wire bit 27 null
    out pins, 2                     ; wire bit 28 pulse
    set pins, 0                     ; wire bit 28 null
    out pins, 2                     ; wire bit 29 pulse
    set pins, 0                     ; wire bit 29 null
    out pins, 2                     ; wire bit 30 pulse
    set pins, 0                     ; wire bit 30 null
    out pins, 2                     ; wire bit 31 pulse
    set pins, 0                     ; wire bit 31 null
    out pins, 2                     ; wire bit 32 pulse
    set pins, 0                     ; wire bit 32 null
    set pins, 0 [7]                 ; 4 bit times of gap before the next word
.wrap
