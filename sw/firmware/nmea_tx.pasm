; NMEA 0183 sentence framer: '$', payload, '*', XOR checksum as two hex digits, CR LF.
;
; Instructions : 126 (of 256)
; Engines/pins : 1 engine. TX = P14 (TX line coder, NRZ, idle high).
; Protocol     : 4800 baud 8N1 (the NMEA 0183 default; 9600 and 38400 are common too). Sentence =
;                '$' + talker/type/fields + '*' + hh + CR LF, where hh is the XOR of every byte
;                between '$' and '*' written as two upper-case hex digits.
; Host         : one word per payload byte (the bytes between '$' and '*'), the last one with
;                bit 8 set; a sentence has at least two payload bytes. The firmware adds '$', '*', the checksum digits and CR LF.
; Timing       : one tick per bit time; the per-byte loop is 18 instructions (checksum, framing),
;                so each character starts 18 bit times after the previous one, 8 idle bit
;                times in between (NMEA 0183 sets no inter-character limit). At 4800 baud
;                that is 267 characters per second.
; Oracle       : sigrok-cli uart (4800 8N1) decodes the bytes; the sentence must equal the
;                published NMEA example "$GPGGA,123519,...*47" and a second sentence whose
;                checksum comes from an independent XOR reference (test_fw_p11_uart.py).
; Spec         : NMEA 0183 v4.11 section 5.3 (sentence structure, checksum field).
.define BAUD 4800
.config {
    out_base=14 out_count=1
    baud=BAUD fclk=60000000
    out_shift_right=1
}
.macro txosr                        ; send OSR[7:0] as one 8N1 frame (clobbers ISR, OSR)
    mov isr, null
    in null, 1
    in osr, 8
    in null, 23
    mov osr, isr
    out line, 9
    mov osr, ~null
    out line, 1
.endm
.macro txy                          ; send the character in y
    mov osr, y
    txosr
.endm
.macro hexy                         ; y = nibble -> send its ASCII hex digit
    add y, 6
    mov isr, null
    in y, 16                        ; newest 16 ISR bits (shift right): MATCH tests bit 4 of n + 6 (n >= 10)
    sub y, 6
    add y, 48
    jmp match \@big
    jmp \@snd
\@big:
    add y, 7
\@snd:
    txy
.endm
    setr matchm, 0x10
    setr matchv, 0x10
    cfg coder_tx mode=nrz idle en
.wrap_target
    set x, 0                        ; checksum
    pull block                      ; first payload byte: wait for data before the '$'
    mov y, osr
    and y, 255
    xor x, y                        ; x = first byte = checksum so far
    set y, 0x24                     ; '$'
    txy
    mov osr, x
    txosr                           ; first payload byte
data:
    pull block
    mov y, osr
    and y, 0x100
    jmp !y more                     ; bit 8 clear: more bytes follow
    mov y, osr
    and y, 255
    xor x, y
    txy
    jmp trailer
more:
    mov y, osr
    and y, 255
    xor x, y
    txy
    jmp data
trailer:
    set y, 0x2A                     ; '*'
    txy
    mov osr, x
    out null, 4
    out y, 4                        ; high nibble
    hexy
    mov osr, x
    out y, 4                        ; low nibble
    hexy
    set y, 13
    txy
    set y, 10
    txy
.wrap
