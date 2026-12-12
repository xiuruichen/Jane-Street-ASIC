; SMBus Write Byte/Word/Block with Packet Error Code, as I2C command words for i2c_ctrl.
;
; Instructions : 37 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pin function except P15, a sink
;                for the TX line coder so the CRC unit sees the bytes. Engine 1 runs
;                i2c_ctrl.pasm (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0,
;                so every word this engine pushes becomes an i2c_ctrl command.
; Protocol     : START, address byte (7-bit address << 1, write), the data bytes, then the PEC
;                byte, STOP. PEC = CRC-8 (poly x^8 + x^2 + x + 1, init 0, MSB first, no
;                reflection) over every byte sent after START, including the address byte
;                with its R/W bit (SMBus 3.0 section 5.3).
; CRC          : bank A must be host-loaded as width 8, poly 0x07, init 0, no reflection,
;                xorout 0 (no preset exists).
; Host         : TX words: N (data bytes that follow the address, 1..255), the 7-bit address,
;                then N bytes (command code, data, ...). One transaction per N + 2 words.
; Timing       : none of its own; the I2C timing is that of i2c_ctrl (100 kHz default).
; Oracle       : crcmod CRC-8 (third-party), the I2C target model and sigrok-cli i2c
;                (stacked on the bus capture). Spec: SMBus 3.0 (PEC), NXP UM10204.
.define DIV 1
.config {
    div=DIV                         ; no timing of its own; build with DIV=2 for divider minimum 2
    out_base=15 out_count=1
    out_shift_right=0 in_shift_right=0
    crc_a=CRC1_PARITY
}
.macro sendbyte                     ; x = byte: feed the CRC, emit WRITE x as an i2c_ctrl word
    mov osr, x
    out null, 24
    out line, 8                     ; the CRC taps the byte, MSB first
    add x, 256                      ; command 1 (WRITE) in bits 10:8
    mov isr, x
    push block
.endm
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block
    mov y, osr
    sub y, 1                        ; y = N - 1
    pull block
    mov isr, osr
    in null, 1                      ; ISR = address << 1: the address byte, R/W = 0
    mov x, isr
    crc reset
    crc enable
    mov isr, null
    push block                      ; START
    sendbyte                        ; address
data:
    pull block
    mov x, osr
    sendbyte
    jmp y-- data
    crc disable
    mov isr, null
    in crc, 8                       ; the PEC
    mov x, isr
    add x, 256
    mov isr, x
    push block                      ; WRITE PEC
    set x, 0x400
    mov isr, x
    push block                      ; STOP
.wrap
