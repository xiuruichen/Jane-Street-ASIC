; HDLC frame transmitter: flags, bit stuffing and FCS-16 (CRC-16/X-25).
;
; Instructions : 32 (of 256)
; Engines/pins : 1 engine. TX = PIN (default P14) from the TX line coder (NRZ, idle high,
;                stuff_len = 5 for the whole run).
; Protocol     : flag 0x7E, payload, FCS (16 bits, LSB first, ones-complement CRC with
;                poly 0x1021, init 0xFFFF, reflected), flag 0x7E. A 0 is inserted after
;                five consecutive 1s between the flags (the coder does it). The CRC
;                covers the payload before stuffing.
; Flags        : stuffing cannot be turned off cheaply, so a flag is not sent as 8 coder
;                bits. Its two 0 bits are coded and the six 1s between them are the idle
;                level of the line (GAP ticks of nothing queued). The trailing 0 of the
;                opening flag is the first bit of the first payload OUT (9 bits), so the
;                payload follows it with no gap. Frames are separated by two flags.
; CRC          : bank A must be loaded by the host as CRC-16/X-25 with init 0xF7EF
;                (width 16, poly 0x1021, reflected in and out, xorout 0xFFFF). 0xF7EF is the
;                register that the leading flag 0 bit (included in the tap) maps to the
;                standard init 0xFFFF; no preset exists.
; Host         : first word = payload byte count (>= 1), then one word per byte
;                (low 8 bits).
; Timing       : one tick per bit (BAUD define, default 64 kbit/s). GAP is the idle wait
;                that makes exactly six 1s; it depends only on the instruction timing.
; Oracle       : crcmod (third-party CRC-16/X-25) and a bit-level HDLC deframer in the
;                test (flag search, destuffing, FCS check). Spec: ISO/IEC 13239.
.define PIN 14
.define BAUD 64000
.define FCLK 60000000
.define GAP 1                       ; idle wait before the first byte (4 other ticks of overhead)
.define GAP2 3                      ; idle wait before the closing 0 (2 ticks less overhead)

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=BAUD fclk=FCLK
    out_shift_right=1
    crc_a=CRC1_PARITY
}
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en stuff=5
.wrap_target
    pull block                      ; payload byte count
    mov x, osr
    sub x, 1
    pull block                      ; first payload byte
    in null, 1
    in osr, 8
    in null, 23
    mov osr, null
    out line, 1                     ; opening flag, leading 0
d1:
    jmp !ltx_empty d1
    nop [GAP]                       ; the six 1s of the flag (idle level)
    mov osr, isr                    ; ISR = first byte << 1: a 0 flag bit, then the byte
    crc reset
    crc enable
    out line, 9
rest:
    jmp !x fin
    sub x, 1
    pull block
    out line, 8
    jmp rest
fin:
    crc disable
    crc emit                        ; FCS, LSB first
    mov osr, null
    out line, 1                     ; closing flag, leading 0
d2:
    jmp !ltx_empty d2
    nop [GAP2]
    mov osr, null
    out line, 1                     ; closing flag, trailing 0
d3:
    jmp !ltx_empty d3
.wrap
