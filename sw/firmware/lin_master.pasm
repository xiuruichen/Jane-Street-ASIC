; LIN 2.x master: sends a frame header (break, sync, protected ID) and the response
; (data bytes and checksum) for a master-published frame.
;
; Instructions : 80 (of 256)
; Engines/pins : 1 engine. LIN TX = PIN (default P14), from the TX line coder (NRZ,
;                idle high). Transceiver is outside the chip.
; Protocol     : 19200 baud 8N1 LSB first. Header: break (>= 13 bit times low, here
;                14), break delimiter (>= 1 bit high), sync 0x55, protected ID (6 bit
;                ID + parity P0 = ID0^ID1^ID2^ID4, P1 = ~(ID1^ID3^ID4^ID5)). Response:
;                data bytes, then checksum = inverted 8-bit sum with carry wraparound
;                (classic: data only; enhanced: PID included, ENH_MASK = 255).
; Host         : first word = frame ID (bits 5:0); then one word per data byte, the
;                last one with bit 8 set. The firmware computes the PID parity and the
;                checksum.
; Timing       : one tick per bit (52.08 us). The break is a LINE_FORCE of 14 slots, the
;                delimiter 1 to 2 bit times. The software path costs about 25 ticks per
;                byte, so there are inter-byte gaps (LIN allows up to 40 % extra
;                frame time; this is for slow bus speeds, see limits in protocols.md).
; Oracle       : sigrok-cli uart + lin decoder (frame fields, PID parity and checksum
;                checks) and the spec table of protected IDs. Spec: LIN 2.1.
.define PIN 14
.define FCLK 60000000
.define ENH_MASK 255                ; 255 = enhanced checksum (LIN 2.x), 0 = classic

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=19200 fclk=FCLK
    out_shift_right=1
}
.macro pt w                         ; ID bit from OSR: toggle the parity bits it feeds
    out y, 1
    jmp !y \@n
    xor x, \w
\@n:
.endm
.macro sendosr                      ; send OSR[7:0] as one 8N1 frame (clobbers OSR, ISR)
    mov isr, null
    in null, 1
    in osr, 8
    in null, 23
    mov osr, isr
    out line, 9
    mov osr, ~null
    out line, 1
.endm
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block                      ; frame ID
    mov x, osr
    and x, 63
    xor x, 128                      ; P1 is inverted
    pt 64                           ; ID0 -> P0
    pt 192                          ; ID1 -> P0, P1
    pt 64                           ; ID2 -> P0
    pt 128                          ; ID3 -> P1
    pt 192                          ; ID4 -> P0, P1
    pt 128                          ; ID5 -> P1   (x = protected ID)
    cfg line_force en               ; break behind anything still on the line
brk:
    jmp !ltx_empty brk
    nop [11]                        ; 14 slots low
    cfg line_force 0                ; delimiter: idle high
    set y, 0x55
    mov osr, y
    sendosr                         ; sync
    mov osr, x
    sendosr                         ; protected ID
    mov y, x
    and y, ENH_MASK                 ; checksum seed
dloop:
    pull block                      ; data byte, bit 8 = last
    mov x, osr
    and x, 255
    add y, x
    mov x, y
    and x, 0xFF00
    jmp !x nofold
    sub y, 255                      ; end-around carry
nofold:
    mov x, osr
    and x, 0x100                    ; x != 0 on the last byte
    sendosr
    jmp !x dloop
    mov x, ~y
    and x, 255
    mov osr, x
    sendosr                         ; checksum
.wrap
