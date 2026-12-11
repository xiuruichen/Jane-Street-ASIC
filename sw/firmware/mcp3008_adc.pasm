; MCP3008 10-bit ADC read over SPI mode 0 (single-ended or differential channel).
;
; Instructions : 25 (of 256)
; Engines/pins : 1 engine. SCK = P0 (side-set), MOSI = P1 (OUT PINS), CS = P2 (SET PINS),
;                MISO = P8 (in_base).
; Protocol     : 24-clock frame (MCP3008 datasheet DS21295, fig. 6-1): byte 1 = 0x01 (start bit),
;                byte 2 = SGL/DIFF, D2, D1, D0 in the top nibble, byte 3 = don't care. The
;                10-bit result is the low 10 bits of the 24 bits shifted in (null bit, then
;                B9..B0 MSB first).
; Host         : TX word = channel nibble (bit 3 = SGL/DIFF: 1 single-ended, bits 2:0 = channel).
;                RX word = the 10-bit conversion result.
; Timing       : SCK = 1 MHz (tick 15 clks, 4 ticks per bit: 2 low, 2 high; MCP3008 mode 0,0 allows
;                up to 3.6 MHz at 5 V, 1.35 MHz at 2.7 V); CS low 1 tick before the first clock;
;                CS high for 4 ticks (1 us) between conversions (datasheet minimum 500 ns). MISO is
;                sampled on the rising edge, two ticks after the device launches it.
; Oracle       : sigrok-cli spi decodes MOSI and MISO bytes (0x01, command, result bytes); the ADC
;                model is written from the datasheet (self-model, test_fw_p11_spi.py).
; Spec         : Microchip MCP3004/3008 datasheet DS21295, SPI timing and fig. 6-1.
.define TICK 15
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=2 set_count=1
    in_base=8
    div=TICK
    out_shift_right=0 in_shift_right=0
}
    set pins, 1 side 0              ; CS high
    set pindirs, 1 side 0
    mov osr, ~null side 0
    out pindirs, 1 side 0           ; MOSI is an output
.wrap_target
    pull block side 0
    mov isr, null side 0
    in null, 7 side 0
    set x, 1 side 0
    in x, 1 side 0                  ; start bit: byte 1 = 0000 0001
    in osr, 4 side 0                ; channel nibble (low 4 bits of the host word)
    in null, 12 side 0
    in null, 8 side 0               ; frame left-aligned in the 32-bit register
    mov osr, isr side 0
    mov isr, null side 0
    set pins, 0 side 0 [1]          ; CS low
    set x, 23 side 0
bit:
    out pins, 1 side 0 [1]          ; MOSI changes while SCK is low
    in pins, 1 side 1               ; rising edge: sample MISO
    jmp x-- bit side 1
    nop side 0                      ; SCK low before CS rises
    set pins, 1 side 0 [3]          ; CS high
    mov x, isr side 0
    and x, 0x3FF side 0
    mov isr, x side 0
    push block side 0
.wrap
