; Wiegand receiver (D0/D1 pulse lines) with both parity checks on the CRC unit.
;
; Instructions : 47 (of 256)
; Engines/pins : 1 engine. D0 = P8, D1 = P9 (inputs, idle high, a pulse pulls one line low).
;                P15 is a sink for the TX line coder so the CRC unit sees every received bit
;                (no pin function).
; Protocol     : Wiegand-26: P1 (even over bits 0..12), 24 data bits, P2 (odd over bits
;                13..25), MSB first. A low pulse on D0 is a 0, on D1 a 1. Pulse 20 to 100 us,
;                period 200 us to 20 ms (the firmware accepts any pulse of at least 10 us).
;                A frame ends when no pulse arrives for 5 ms.
; CRC          : bank A = CRC1_PARITY (even parity, init 0, residue 0) checks bits 0..12;
;                bank B must be host-loaded as a 1-bit CRC with poly 1, init 0 and residue 1
;                (odd parity) for bits 13..25; no preset exists.
; Host         : two RX words per frame: the received bits right-aligned (first bit
;                highest), then a status word = bit count | 1 << 8 if P1 is good | 1 << 9
;                if P2 is good. Frames of other lengths are reported with their count
;                and the P2 flag meaning only for the bits seen.
; Timing       : tick = 2 us (div = fclk / 500000); the polling loop is 5 ticks (10 us).
; Oracle       : stimulus decoded by sigrok-cli wiegand; the firmware words and status are
;                compared with the decoded card. Spec: Wiegand interface (SIA AC-01).
.define FCLK 60000000
.config {
    in_base=8
    out_base=15 out_count=1
    out_shift_right=1 in_shift_right=0
    baud=500000 fclk=FCLK
    crc_a=CRC1_PARITY
}
    cfg coder_tx mode=nrz idle en
.wrap_target
    set y, 0
    mov isr, null
    cfg crc_ctl bank=b
    crc reset
    cfg crc_ctl bank=a
    crc reset
    crc enable
first:
    mov x, pins
    and x, 3
    xor x, 3
    jmp !x first                    ; wait for the first pulse (no timeout)
    jmp got
next:
    setr tmr, 2500                  ; 5 ms without a pulse ends the frame
poll:
    jmp tmr_z done
    mov x, pins
    and x, 3
    xor x, 3
    jmp !x poll                     ; both lines high: keep polling
got:
    sub x, 1                        ; D0 low (x = 1) -> 0, D1 low (x = 2) -> 1
    in x, 1
    mov osr, x
    out line, 1                     ; the CRC taps the bit
    add y, 1
    mov x, y
    xor x, 13
    jmp !x swb
    jmp rel
swb:
    cfg crc_ctl bank=b              ; bits 13.. go to the odd-parity bank
    crc enable
rel:
    wait 1 pin 0
    wait 1 pin 1
    jmp next
done:
    push block                      ; word 1: the received bits
    mov isr, null
    cfg crc_ctl bank=b
    set x, 0
    jmp !crc_ok p2n
    set x, 1
p2n:
    in x, 1                         ; bit 9: P2 good
    cfg crc_ctl bank=a
    set x, 0
    jmp !crc_ok p1n
    set x, 1
p1n:
    in x, 1                         ; bit 8: P1 good
    in y, 8                         ; bits 7:0: bit count
    push block                      ; word 2: status
.wrap
