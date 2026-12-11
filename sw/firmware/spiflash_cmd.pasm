; SPI NOR flash command sender (mode 0, 8-bit, CS held across a whole command).
;
; Instructions : 15 (of 256)
; Engines/pins : 1 engine. SCK = P0 (side-set), MOSI = P1 (OUT PINS), CS = P2 (SET PINS).
;                MISO is not sampled (output-only command sender).
; Protocol     : each TX word is one byte (bits 7:0); bit 8 set marks the last byte of a
;                command, after which CS rises. So a command is its opcode, address and
;                data bytes (0x9F JEDEC ID, 0x06 write enable, 0x02 page program,
;                0x20 sector erase, 0x03 read, 0x05 read status).
; Timing       : SCK = 5 MHz (tick = 100 ns, two ticks per bit); CS low 0.4 us before
;                the first clock and high 0.4 us after the last.
; Oracle       : sigrok-cli spi + spiflash decoders (command names, addresses, data).
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=2 set_count=1
    out_shift_right=0
    div=6
}
    set pins, 1 side 0
    set pindirs, 1 side 0
    mov pindirs, ~null side 0
.wrap_target
    set pins, 0 side 0 [3]          ; CS low
next:
    pull block side 0
    mov y, osr                      ; y = byte | last << 8
    out null, 24                    ; OSR = byte in bits 31:24 .. shifted so 8 bits remain
    set x, 7 side 0
b:
    out pins, 1 side 0
    jmp x-- b side 1
    mov osr, y
    out null, 23
    out x, 1 side 0                 ; x = last flag (bit 8)
    jmp !x next side 0
    set pins, 1 side 0 [3]          ; CS high
.wrap
