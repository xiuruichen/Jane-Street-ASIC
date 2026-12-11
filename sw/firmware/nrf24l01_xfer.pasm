; nRF24L01(+) SPI transaction engine: command byte, then N data bytes, STATUS and read data returned.
;
; Instructions : 29 (of 256)
; Engines/pins : 1 engine. SCK = P0 (side-set), MOSI = P1 (OUT PINS), CSN = P2 (SET PINS),
;                MISO = P8 (in_base). CE and IRQ are plain host-side pins (not used here).
; Protocol     : SPI mode 0, MSB first. CSN low, command byte (R_REGISTER = reg, W_REGISTER =
;                0x20 | reg, R_RX_PAYLOAD 0x61, W_TX_PAYLOAD 0xA0, FLUSH_TX 0xE1, NOP 0xFF, ...),
;                then N data bytes, CSN high. The first byte shifted out of MISO is always STATUS.
; Host         : header word = N << 8 | command byte (N = 0..127), then N data words (low 8 bits
;                each; 0xFF NOPs for a read). RX words: STATUS, then one word per data byte (the
;                byte shifted in from MISO: read data, or STATUS again for a write).
; Timing       : SCK = 5 MHz (tick 50 ns, 4 ticks per bit; the nRF24L01+ allows up to 10 MHz).
;                CSN low to the first SCK edge 2.25 us and last SCK edge to CSN high 2.25 us
;                (datasheet T_cc and T_cch minimum 2 us), CSN inactive 2.25 us (T_cwh minimum
;                50 ns).
; Oracle       : sigrok-cli spi + nrf24l01 decoder (commands, register names, payload) on the pin
;                trace; device model written from the datasheet (self-model).
; Spec         : Nordic nRF24L01+ product specification v1.0, section 8 (SPI) and 8.3 (commands).
.define TICK 3
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=2 set_count=1
    in_base=8
    div=TICK
    out_shift_right=0 in_shift_right=0
}
.macro xfer8                        ; OSR[31:24] out, MISO into ISR (shifted in from the bottom)
    set x, 7 side 0
\@b:
    out pins, 1 side 0 [1]
    in pins, 1 side 1
    jmp x-- \@b side 1
.endm
    set pins, 1 side 0              ; CSN high
    set pindirs, 1 side 0
    mov osr, ~null side 0
    out pindirs, 1 side 0
.wrap_target
    pull block side 0
    out null, 17 side 0             ; header: N in bits 14:8, command byte in bits 7:0
    out y, 7 side 0                 ; y = N
    set pins, 0 side 0 [31]         ; CSN low, then 2.25 us before the first clock
    nop side 0 [12]
    mov isr, null side 0
    xfer8                           ; command byte, STATUS in
    push block side 0
more:
    jmp y-- body side 0
    jmp fin side 0
body:
    pull block side 0
    out null, 24 side 0             ; the data byte to the top
    xfer8
    push block side 0
    jmp more side 0
fin:
    nop side 0 [31]                 ; SCK low, 2.25 us hold
    nop side 0 [12]
    set pins, 1 side 0 [31]         ; CSN high for 2.25 us
    nop side 0 [12]
.wrap
