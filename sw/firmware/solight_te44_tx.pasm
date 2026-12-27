; Solight TE44 / TE66, EMOS E0107T temperature sensor frame (433.92 MHz OOK), pulse-distance coded, with CRC-8.
;
; Instructions : 43 (of 256)
; Engines/pins : 1 engine. RF = P14 (SET pin), idle low, high = carrier on. The line coder drives P15: it only feeds the CRC.
; Protocol     : a row is 37 bits, MSB first: id (8), battery and channel (4), temperature (12), 1111, CRC-8 (8), 0. Each bit
;                is a mark and then a gap: 972 us for a 0, 1932 us for a 1. A last mark and a 3880 us gap end the row. A
;                receiver wants the same row at least three times.
; Host         : one 32-bit TX word per row: the 24 data bits, then 0xF0. The engine adds the CRC and the last 0.
; CRC          : poly 0x31, start value 0x6C, over the word above. crc_a = CRC8_MAXIM starts at 0, so the engine feeds
;                the byte PREFIX first: it takes the register from 0 to 0x6C. `in crc` returns the register bit-reversed
;                and `mov osr, ::isr` turns it back.
; Timing       : tick = 12 us (divider 720 at 60 MHz). Mark 516 us, gaps exactly 972 and 1932 us, row gap 3876 us.
; Structure    : one bit loop sends two parts. pull_thresh = 28, so `jmp osre` ends the 28 data bits, and also the CRC and
;                the last 0, which start with 19 bits already counted as shifted out. Y = parts left.
; Oracle       : rtl_433 25.12, decoder 85 (solight_te44.c), and an encoder written in the test.
.define PIN 14
.define FCLK 60000000
.define PREFIX 43
.config { set_base=PIN set_count=1  out_base=PIN+1 out_count=1  out_shift_right=0 in_shift_right=0 pull_thresh=28
          div=FCLK*3/250000  crc_a=CRC8_MAXIM }
    set pindirs, 1
    set pins, 0
    cfg coder_tx mode=nrz idle en
row:
    pull block
    mov isr, osr                    ; keep the row
    crc reset
    crc enable
    set y, PREFIX
    mov osr, y
    out null, 24
    out line, 8                     ; start value 0x6C
    mov osr, isr
    out line, 32
    crc disable
    mov osr, isr                    ; part 1: 28 data bits
    set y, 1
bit:
    set pins, 1 [31]                ; mark: 43 ticks
    nop [8]
    out x, 1
    jmp !x zero
    set pins, 0 [31]                ; a 1 has 80 ticks more gap than a 0
    nop [31]
    nop [15]
zero:
    set pins, 0 [31]                ; 81 ticks up to the next mark, on every path
    nop [31]
    jmp osre next
    nop [14]
    jmp bit
next:
    jmp y-- check
    nop [14]
    set pins, 1 [31]                ; last mark: 43 ticks
    nop [10]
    set pins, 0 [20]
    set y, 7 [15]
gap:
    nop [31]
    jmp y-- gap
    jmp row
check:
    mov isr, null
    in crc, 8
    in null, 19
    mov osr, ::isr
    out null, 19 [9]                ; part 2: the CRC and a 0, nine bits left before the threshold
    jmp bit
