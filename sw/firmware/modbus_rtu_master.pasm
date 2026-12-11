; Modbus RTU master: sends a request frame with the CRC-16/MODBUS from the CRC unit.
;
; Instructions : 34 (of 256)
; Engines/pins : 1 engine. TX = PIN (default P14), TX line coder (NRZ, idle high).
;                RS-485 driver enable is not generated here.
; Protocol     : 9600 or 19200 baud (BAUD) 8N1. Frame = address, function,
;                data, CRC low byte, CRC high byte; >= 3.5 character times of silence
;                between frames (about 6 ms here, after every request).
; CRC          : bank A must be loaded by the host as CRC-16/MODBUS (width 16, poly
;                0x8005, init 0xFFFF, reflected in and out, xorout 0); no preset exists.
;                CRC is enabled only around the 8 data bits of each OUT LINE, so framing
;                bits never enter it. Each character is followed by 6 extra mark bits
;                (the stop bit, extended): the pipeline needs them to keep the coder fed
;                between the separate OUT LINEs, and RTU allows gaps up to 1.5 characters.
; Host         : first word = number of payload bytes (address, function, data); then one
;                word per payload byte (low 8 bits). The CRC bytes are appended.
; Timing       : one tick per bit (104.17 us).
; Oracle       : sigrok-cli uart + modbus decoder (function, address, CRC check) and
;                crcmod (third-party CRC-16/MODBUS) for the expected bytes.
;                Spec: Modbus over serial line V1.02.
.define PIN 14
.define FCLK 60000000
.define BAUD 9600

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=BAUD fclk=FCLK
    out_shift_right=1 in_shift_right=1
}
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en
    set y, 0x7F                     ; 7 mark bits then a 0: stop bit + 6 extra mark bits + start bit
.wrap_target
    pull block                      ; payload length
    mov x, osr
    sub x, 1
    crc reset
    mov osr, y
    out line, 8                     ; marks, then the start bit of the first byte
nb:
    pull block
    crc enable
    out line, 8                     ; data bits, LSB first, CRC enabled only here
    crc disable
    set y, 0x7F
    mov osr, y
    out line, 8                     ; stop + marks + next start bit
    jmp x-- nb
    mov isr, null
    in crc, 16
    in null, 16                     ; ISR[15:0] = CRC, low byte first on the wire
    mov osr, isr
    out line, 8                     ; CRC low byte (start bit already queued)
    set y, 0x7F
    mov osr, y
    out line, 8
    in null, 8                      ; ISR >> 8: the CRC high byte
    mov osr, isr
    out line, 8
    mov osr, ~null
    out line, 1                     ; final stop bit
    nop [31]                        ; silence between frames: 32 + 32 ticks (the test
    nop [31]                        ; measures >= 3.5 character times = 38.5 bits)
    set y, 0x7F
.wrap
