; Futaba S.BUS transmitter: 8E2 at 100000 baud, inverted line, on P14. Frame bytes from the host.
;
; Instructions : 16 (of 256)
; Engines/pins : 1 engine. TX = P14 through the TX line coder (NRZ, invert). Parity from CRC bank A.
; Protocol     : S.BUS (Futaba). Logical UART 8 data bits, even parity, 2 stop bits, inverted on the
;                wire (idle low, start bit high). 25-byte frame: 0x0F start byte, 22 data bytes
;                (16 x 11-bit channels, LSB first), flag byte, 0x00 end byte. Frame repeat 14 ms
;                (7 ms fast mode). Source: web summary of the Futaba S-BUS description (secondary,
;                unverified: frame layout and UART settings agree across sources; flag bit positions
;                are not confirmed).
; Host         : one TX word per byte (low 8 bits), 25 words per frame, start byte and end byte
;                included. The host also supplies the frame period (the FIFO is fed at 14 ms).
;                The engine adds the UART framing, the inversion and the parity. Constant bytes are
;                host-supplied: inserting them in the engine costs instructions the loop does not
;                have room for at this size.
; Timing       : one tick per bit, divider = FCLK/100000 (600 at 60 MHz, 10 us per bit). Frame of
;                12 bits per byte = 120 us per byte, 3 ms per frame of data (plus the host gap).
; Oracle       : sw/tests/test_fw_sbus.py, an independent decoder on the pin edges with the inverted
;                UART levels written out from the spec.
; Spec         : Futaba S.BUS description as summarised above (not verified against a primary
;                document; no official Futaba text reachable).
.define PIN 14
.define FCLK 60000000
.define BAUD 100000
.define DATA_BITS 8
.define PARITY 1
.define STOP_BITS 2

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=BAUD fclk=FCLK
    out_shift_right=1
    crc_a=CRC1_PARITY
}
    set pins, 0                 ; idle low (inverted line)
    set pindirs, 1
    cfg coder_tx mode=nrz invert idle en    ; TX coder drives PIN inverted, idle level 1 before invert
    set x, PARITY
    crc enable
.wrap_target
    pull block                  ; OSR = byte
    in null, 1                  ; ISR = byte << 1 (start bit 0)
    in osr, DATA_BITS
    in null, 31 - DATA_BITS
    mov osr, isr
    crc reset
    out line, DATA_BITS + 1     ; start + data, LSB first
    jmp !x nopar
    crc emit                    ; even-parity bit
nopar:
    mov osr, ~null
    out line, STOP_BITS         ; stop bits = 1 (inverted to 0 on the wire)
.wrap
