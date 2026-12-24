; KNX TP1 (twisted pair) telegram transmitter: 8E1 at 9600 bit/s on P14. Telegram bytes from the host.
;
; Instructions : 16 (of 256)
; Engines/pins : 1 engine. TX = P14 through the TX line coder (NRZ, idle high, no inversion).
;                The bus transceiver (TP-UART or equivalent) is outside the chip; P14 is the TX pin.
; Protocol     : KNX TP1 byte format: asynchronous UART, 8 data bits LSB first, even parity, 1 stop bit,
;                start bit low, idle high. Telegram bytes are sent as given by the host.
;                Source: web summaries (secondary, unverified): 9600 bit/s signalling, 8E1 framing;
;                the KNX Twisted Pair specification was not reachable in this session.
; Host         : one TX word per byte (low 8 bits). The host supplies the whole telegram: control,
;                source, destination, NPCI/length, data and checksum. The engine adds the framing and
;                the even parity bit, nothing else.
; ACK / timeout: NOT implemented. The receive side (0xCC ACK byte within the TP-UART time window,
;                retransmit on timeout) is not in this program; it needs the RX path and the bus
;                transceiver, which the chip does not drive here.
; Timing       : one tick per bit, divider = FCLK/9600 (6250 clk per bit at 60 MHz, 104.2 us per bit).
; Oracle       : sw/tests/test_fw_knx_tp1.py, an independent UART decoder on the pin edges.
; Spec         : as above (secondary, unverified).
.define PIN 14
.define FCLK 60000000
.define BAUD 9600
.define DATA_BITS 8
.define PARITY 1
.define STOP_BITS 1

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=BAUD fclk=FCLK
    out_shift_right=1
    crc_a=CRC1_PARITY
}
    set pins, 1                 ; idle high
    set pindirs, 1
    cfg coder_tx mode=nrz idle en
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
    out line, STOP_BITS         ; one stop bit (high)
.wrap
