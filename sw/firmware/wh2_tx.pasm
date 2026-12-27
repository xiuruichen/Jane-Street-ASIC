; Fine Offset WH2 / WH5 temperature and humidity sensor frame (433.92 MHz OOK), pulse-width coded, with CRC-8.
;
; Instructions : 37 (of 256)
; Engines/pins : 1 engine. RF = P14 (SET pin), idle low, high = carrier on. The line coder drives P15: it only feeds the CRC.
; Protocol     : 48 bits, MSB first: preamble 0xFF, four data bytes, CRC-8 of the data bytes (poly 0x31, init 0, not
;                reflected). A 1 is a 544 us mark, a 0 a 1524 us mark, and a 1036 us space follows every mark.
; Host         : one 32-bit TX word per frame, data byte 0 in bits 31:24. The engine adds the preamble and the CRC.
; CRC          : crc_a = CRC8_MAXIM, used for its poly and init. The data bits enter MSB first, so the register holds the
;                non-reflected CRC. `in crc` returns it bit-reversed and `mov osr, ::isr` turns it back.
; Timing       : tick = 20 us (divider 1200 at 60 MHz). Marks 540 and 1520 us, every space 1040 us: all within 4 us of
;                the published values. The space also holds the work between two parts of the frame.
; Structure    : one bit loop sends three parts, each loaded into the OSR so that `jmp osre` ends it. Y = parts left.
; Oracle       : rtl_433 25.12, decoder 18 (fineoffset.c), and an encoder written in the test.
.define PIN 14
.define FCLK 60000000
.config { set_base=PIN set_count=1  out_base=PIN+1 out_count=1  out_shift_right=0  div=FCLK/50000  crc_a=CRC8_MAXIM }
    set pindirs, 1
    set pins, 0
    cfg coder_tx mode=nrz idle en
frame:
    pull block
    mov isr, osr                    ; keep the data bytes
    crc reset
    crc enable
    out line, 32                    ; all 32 data bits go through the CRC
    crc disable
    mov osr, ~null
    out null, 24                    ; part 1: eight ones
    set y, 2
bit:
    out x, 1
    jmp !x zero
    set pins, 1 [25]                ; mark of a 1: 27 ticks with the jmp
    jmp space
zero:
    set pins, 1 [31]                ; mark of a 0: 76 ticks
    nop [31]
    nop [11]
space:
    set pins, 0 [31]                ; space: 52 ticks up to the next mark, on every path
    jmp osre next
    nop [15]
    jmp bit
next:
    jmp y-- part
    nop [31]                        ; end of the frame: the line stays low for more than 3 ms
    nop [31]
    nop [31]
    nop [31]
    jmp frame
part:
    jmp !y check
    mov osr, isr [13]               ; part 2: the data bytes
    jmp bit
check:
    mov isr, null
    in crc, 8
    mov osr, ::isr
    out null, 24 [10]               ; part 3: the CRC, eight bits left in the OSR
    jmp bit
