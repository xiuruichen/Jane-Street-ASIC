; DShot600 ESC throttle frame transmitter (16 bits, CRC nibble from the CRC unit).
;
; Instructions : 24 (of 256)
; Engines/pins : 1 engine. SIGNAL = PIN (default P14, side-set). P15 is a sink for the
;                TX line coder (only so the CRC tap sees the data bits; no pin function).
; Protocol     : 16 bits MSB first = 11-bit throttle, 1 telemetry-request bit, 4-bit CRC.
;                CRC = XOR of the three nibbles of the 12 data bits. Bit period 1.67 us:
;                a 1 is high 75 percent (1.25 us), a 0 is high 37.5 percent (0.625 us).
;                Frames are separated by a low gap of >= 40 us (here about 53 us).
; CRC          : the XOR of nibbles is the remainder modulo x^4 + 1, so bank A is a
;                width-4 CRC with poly 0x1, init 0, no reflection; the host loads it
;                (no preset exists).
; Host         : one TX word per frame = throttle << 1 | telemetry (12 bits, right-aligned).
; Timing       : div = 12.5 clks per tick, 8 ticks per bit (100 clks = 1.667 us).
; Oracle       : self-oracle in the test (pulse-width decoder and nibble-XOR CRC) since
;                sigrok has no DShot decoder. Spec: Betaflight DShot protocol notes.
.define PIN 14
.side_set 1

.config {
    side_base=PIN
    out_base=15 out_count=1
    out_shift_right=0 in_shift_right=0
    div=12.5
    crc_a=CRC1_PARITY
}
.macro dbits
\@b:
    out x, 1        side 1
    jmp !x \@z      side 1 [1]
    nop             side 1 [2]
    jmp y-- \@b     side 0 [1]
    jmp \@e         side 0
\@z:
    nop             side 0 [3]
    jmp y-- \@b     side 0
\@e:
.endm
    set pindirs, 1 side 0
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block side 0
    mov y, osr                      ; y = 12-bit value (right-aligned)
    out null, 20 side 0             ; value to the top of OSR
    crc reset side 0
    crc enable side 0
    out line, 12 side 0             ; CRC taps the 12 data bits (MSB first)
    crc disable side 0
    mov isr, null side 0
    in y, 12 side 0
    in crc, 4 side 0                ; ISR = value << 4 | CRC nibble
    mov osr, isr side 0
    out null, 16 side 0             ; frame to the top of OSR
    set y, 15 side 0
    dbits                           ; 16 bits
    nop side 0 [31]
    nop side 0 [31]
.wrap
