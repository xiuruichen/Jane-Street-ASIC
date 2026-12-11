; Wiegand-26 transmitter (D0/D1 pulse lines) with both parity bits from the CRC unit.
;
; Instructions : 35 (of 256)
; Engines/pins : 1 engine. D0 = P13, D1 = P14 (SET group, idle high, a pulse pulls one
;                line low). P15 carries the TX line coder's bit stream into the CRC
;                tap and is otherwise unused (a sink; no pin function).
; Protocol     : 26 bits MSB first: even parity over the first 12 data bits, 24 data
;                bits (8 facility + 16 card), odd parity over the last 12 data bits.
;                A 1 is a pulse on D1, a 0 a pulse on D0. Pulse 100 us, period 1 ms.
; CRC          : bank A = CRC1_PARITY (x + 1, init 0: even parity). Bank B must be
;                loaded by the host as a 1-bit CRC with poly 1 and init 1 (odd parity;
;                no preset exists, so this is a host-loaded bank, see the test).
; Host         : one TX word per card, the 24 data bits right-aligned.
; Timing       : tick = 50 us (div = fclk / 20000); pulse 2 ticks, period 20 ticks.
; Oracle       : sigrok-cli wiegand (bitwidth 1 ms, active low). Spec: Wiegand
;                interface (SIA AC-01 26-bit format).
.define FCLK 60000000

.config {
    set_base=13 set_count=2
    out_base=15 out_count=1
    out_shift_right=0 in_shift_right=0
    baud=20000 fclk=FCLK
    crc_a=CRC1_PARITY
}
    set pins, 3
    set pindirs, 3
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block
    mov y, osr                      ; keep the 24 data bits
    mov isr, null
    out null, 8
    crc reset
    crc enable
    out line, 12                    ; first 12 data bits through the CRC tap
    crc disable
    in crc, 1                       ; even parity bit
    mov osr, y
    in osr, 24                      ; ISR = P1 << 24 | data
    mov osr, y
    out null, 20
    cfg crc_ctl bank=b
    crc reset
    crc enable
    out line, 12                    ; last 12 data bits through bank B (odd parity)
    crc disable
    in crc, 1                       ; ISR = 26-bit frame
    cfg crc_ctl bank=a
    mov osr, isr
    out null, 6
    set x, 25
bit:
    out y, 1
    jmp !y zero
    set pins, 1                     ; 1: pulse D1 low
    jmp gap
zero:
    set pins, 2                     ; 0: pulse D0 low
    nop
gap:
    set pins, 3 [14]
    jmp x-- bit
    nop [31]                        ; card gap
.wrap
