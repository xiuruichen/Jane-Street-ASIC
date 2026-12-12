; 24Cxx I2C EEPROM access: page write and random/sequential read, as i2c_ctrl command words.
;
; Instructions : 76 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words
;                this engine pushes are i2c_ctrl commands. Read data and ACK results collect
;                in engine 1's RX ring.
; Protocol     : write: START, 0xA0 | A2 A1 A0 << 1 | W, address high byte, address low byte
;                (24C32 and larger, 16-bit address), data bytes (page write), STOP.
;                read: the same address phase, then repeated START, 0xA0 | A2 A1 A0 << 1 | R
;                and N reads (ACK on all but the last), STOP (random read + sequential read).
; Host         : TX words: operation (0 write, 1 read), device select bits A2 A1 A0 (0..7),
;                16-bit address, byte count N (1..255), and for a write N data words.
; Timing       : none of its own (i2c_ctrl: 100 kHz default). The write cycle time of the
;                EEPROM (5 ms) is the host's job: it waits before the next access.
; Oracle       : sigrok-cli i2c (address, direction and data bytes; the eeprom24xx decoder
;                only knows 1-byte word addresses, so it is not used) plus the I2C target
;                model. Spec: Microchip 24LC32A datasheet, NXP UM10204.
.define DIV 1
.config {
    div=DIV                         ; no timing of its own; build with DIV=2 for divider minimum 2
    out_shift_right=0 in_shift_right=0
}
.macro wr                           ; push the i2c_ctrl WRITE word for the byte in x
    add x, 256
    mov isr, x
    push block
.endm
.macro startc
    mov isr, null
    push block                      ; command 0 = START (also repeated START)
.endm
.macro addr16                       ; address word -> two WRITE words
    pull block
    out null, 16
    out x, 8
    wr
    out x, 8
    wr
.endm
.wrap_target
    pull block
    mov y, osr                      ; operation
    jmp !y wpath
rpath:
    pull block
    mov isr, osr                    ; A2 A1 A0
    in null, 1
    mov x, isr
    add x, 0xA0                     ; device select, R/W = 0
    mov y, x                        ; keep it for the read phase
    startc
    wr
    addr16
    startc                          ; repeated START
    mov x, y
    add x, 1                        ; device select, R/W = 1
    wr
    pull block
    mov y, osr
    sub y, 1                        ; y = N - 1
rl:
    jmp !y rlast
    set x, 0x200
    mov isr, x
    push block                      ; READ + ACK
    sub y, 1
    jmp rl
rlast:
    set x, 0x300
    mov isr, x
    push block                      ; READ + NACK (last byte)
    jmp stop
wpath:
    pull block
    mov isr, osr
    in null, 1
    mov x, isr
    add x, 0xA0
    startc
    wr
    addr16
    pull block
    mov y, osr
    sub y, 1                        ; y = N - 1
wd:
    pull block
    mov x, osr
    wr
    jmp y-- wd
stop:
    set x, 0x400
    mov isr, x
    push block                      ; STOP
.wrap
