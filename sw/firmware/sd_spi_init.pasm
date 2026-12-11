; SD card SPI-mode command engine: power-up clocks, command frames, R1/R7/R3 response polling.
;
; Instructions : 67 (of 256)
; Engines/pins : 1 engine. SCK = P0 (side-set), MOSI = P1 (OUT PINS), CS = P2 (SET PINS),
;                MISO = P8 (in_base).
; Protocol     : SPI mode 0, MSB first. At start CS stays high while 80 clocks with MOSI high are
;                sent (spec minimum 74). Per command: CS low, 6 bytes (0x40 | index, 32-bit
;                argument, CRC7 << 1 | 1), then MISO is polled with 0xFF bytes for up to 8 byte
;                times (NCR) until a byte with bit 7 clear arrives (R1; the timeout allows about 12 byte times, the spec NCR maximum is 8); with the R7/R3 flag
;                four more bytes are read (CMD8 R7, CMD58 R3). CS goes high and 8 extra clocks
;                follow. Used for the init sequence CMD0, CMD8, CMD55 + ACMD41 (repeat while R1 is
;                1), CMD58.
; Host         : words per command: [0] 0x40 | index (or 0x100 = switch to the fast clock),
;                [1] argument, [2] CRC byte (CRC7 << 1 | 1; the host supplies it, CMD0 = 0x95,
;                CMD8 with 0x1AA = 0x87) | 0x100 if a 32-bit R7/R3 tail follows. RX words per
;                command: R1 (0xFF if no response within about 12 byte times), then the 32-bit tail if asked.
; Timing       : the init clock is 400 kHz inside a byte (tick 15 clks, 10 ticks per bit; init
;                limit 100-400 kHz) with 3 extra ticks between bytes (about 386 kHz average). The fast command switches the divider to 3 clks
;                per tick = 2 MHz. CS low at least 1 us before the first clock (21 ticks); the 8-clock trailer
;                follows CS high.
; Oracle       : sigrok-cli spi + sdcard_spi decoder (command names, arguments, R1/R7/R3 tokens)
;                on the pin trace; card model written from the simplified spec (self-model).
; Spec         : SD Physical Layer Simplified Specification v9.00, section 7.2 (SPI mode), 7.3.1
;                (command format, CRC7 constants), 6.4.1 (power-up, 74 clocks).
.define TICK 15
.define FAST 3
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=2 set_count=1
    in_base=8
    div=TICK
    out_shift_right=0 in_shift_right=0
}
.macro xfer_tx n                    ; send the top n bits of OSR, no sampling; 10 ticks per bit
    set x, \n - 1 side 0
\@b:
    out pins, 1 side 0 [4]
    nop side 1 [3]
    jmp x-- \@b side 1
.endm
.macro xfer_rx n                    ; clock out ones, shift n MISO bits into ISR
    mov osr, ~null side 0
    set x, \n - 1 side 0
\@b:
    out pins, 1 side 0 [4]
    in pins, 1 side 1 [3]
    jmp x-- \@b side 1
.endm
    set pins, 1 side 0              ; CS high
    set pindirs, 1 side 0
    mov osr, ~null side 0
    out pindirs, 1 side 0           ; MOSI is an output, idles high
    set y, 9 side 0
pwr:
    mov osr, ~null side 0
    xfer_tx 8                       ; 10 x 8 = 80 clocks with CS and MOSI high
    jmp y-- pwr side 0
.wrap_target
    pull block side 0               ; command byte
    mov y, osr side 0
    and y, 0x100 side 0
    jmp !y cmd side 0
    setr div, FAST side 0           ; 0x100: fast clock
    jmp skip side 0
cmd:
    set pins, 0 side 0 [20]         ; CS low, 21 ticks before the first clock
    out null, 24 side 0
    xfer_tx 8
    pull block side 0
    xfer_tx 32
    pull block side 0
    mov y, osr side 0
    and y, 0x100 side 0             ; y != 0: R7/R3 tail
    out null, 24 side 0
    xfer_tx 8
    setr tmr, 1000 side 0           ; about 12 byte times (a byte is 80 ticks)
poll:
    mov isr, null side 0
    xfer_rx 8
    mov x, isr side 0
    and x, 0x80 side 0
    jmp !x got side 0
    jmp tmr_z none side 0
    jmp poll side 0
none:
    push block side 0               ; no response: the last polled byte (bit 7 set) is the R1 word
    set pins, 1 side 0
    jmp trailer side 0
got:
    push block side 0               ; R1 (ISR holds the byte in its low 8 bits)
    jmp !y done side 0
    mov isr, null side 0
    xfer_rx 32
    push block side 0
done:
    set pins, 1 side 0              ; CS high
trailer:
    mov osr, ~null side 0
    xfer_tx 8                       ; 8 clocks after CS high
skip:
    nop side 0
.wrap
