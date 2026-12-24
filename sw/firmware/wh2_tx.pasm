; Fine Offset WH2 / WH5 temperature and humidity sensor frame (433.92 MHz OOK), pulse-width coded, with CRC-8.
;
; Instructions : 94 (of 256)
; Engines/pins : 1 engine. RF output PIN = P14 (SET PINS), idle low, high = mark. Line coder sink = P15 (CRC taps only).
; Protocol     : one frame of 48 bits, sent MSB first: preamble 8 x 1 (0xFF), four data bytes, then CRC-8 of the data bytes
;                (poly 0x31, init 0x00, no reflection, no xorout). A bit is its mark width: 1 = 544 us, 0 = 1524 us. Every bit
;                is followed by a 1036 us space. The frame ends with a space of about 3.1 ms (above the 1200 us reset gap).
; Host         : one 32-bit TX word per frame: the four data bytes, byte 0 in bits [31:24]. The engine adds the preamble and the CRC.
; CRC          : crc_a = CRC8_MAXIM, used with its poly 0x31 and init 0. The engine feeds the data bits MSB first (out line taps
;                them as they enter the line buffer), so the register is the plain non-reflected CRC-8. `in crc, 8` gives the
;                value (reflected register), which `mov osr, ::isr` turns back into MSB-first wire order.
; Timing       : tick = 4 us (div 240 clks at 60 MHz). Mark widths are whole ticks: 136 (544 us), 380 (1520 us; 1524 us exact
;                is 381 ticks, one tick short). Nominal space 259 ticks (1036 us). Measured on the pin test: 1048 us after the
;                preamble, 1056 us after the last data bit (CRC setup ticks), frame gap about 3212 us. Decoder tolerance is +-160 us.
; Assumptions  : (1) the decoder (rtl_433) has no mark width tables beyond short/long +-160 us, so the 4 us rounding is harmless.
;                (2) the preamble is a fixed sequence of 1s (no OSR use), so it does not need the payload.
; Oracle       : rtl_433 25.12 decoder id 18 (fineoffset.c, "Fine Offset Electronics, WH2, WH5, Telldus"): frame 48 bits,
;                preamble 0xFF, CRC8 check of bytes 0..3 against byte 4. Also an independent Python encoder in test_fw_wh2.py.
;                Source: rtl_433 src/devices/fineoffset.c, tag 25.12.
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    out_shift_right=0
    div=FCLK / 250000
    crc_a=CRC8_MAXIM
}
    set pindirs, 1
    set pins, 0
    cfg coder_tx mode=nrz idle en
frame:
    pull block                      ; OSR = 4 data bytes
    mov isr, osr                    ; ISR = copy of the payload
    crc reset
    crc enable
    out line, 32                    ; taps the 32 data bits into the CRC, MSB first
    crc disable
    mov osr, isr                    ; OSR = payload again
    set y, 7                        ; preamble: 8 ones
pre:
    set pins, 1 [7]                 ; mark 544 us
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    set pins, 0 [1]                 ; space 1036 us
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    jmp y--, pre
    set y, 31                       ; 32 data bits
dat:
    out x, 1                        ; X = next bit
    jmp !x dzero
    set pins, 1 [6]                 ; "1": mark 544 us
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    jmp dsp
dzero:
    set pins, 1 [28]                ; "0": mark 1524 us
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
dsp:
    set pins, 0 [31]                ; space 1036 us
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    jmp y--, dat
    mov isr, null
    in crc, 8                       ; ISR = CRC-8 value
    mov osr, ::isr                  ; low byte = CRC value, bit-reversed
    out null, 24                    ; CRC now leaves MSB first from bit 7 of the low byte
    set y, 7
cbit:
    out x, 1
    jmp !x czero
    set pins, 1 [6]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    jmp csp
czero:
    set pins, 1 [28]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
csp:
    set pins, 0 [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    jmp y--, cbit
    set y, 15                       ; frame end: 16 x 32 clks of low, on top of the last space
gap:
    nop [31]
    jmp y--, gap
    jmp frame
