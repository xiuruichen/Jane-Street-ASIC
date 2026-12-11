; UART half-duplex RS-485 transmitter with driver-enable (DE) control.
;
; Instructions : 28 (of 256)
; Engines/pins : 1 engine. TX = P14 (TX line coder), DE = P0 (SET pin, high = driver on).
; Protocol     : asynchronous serial 8N1 (default 115200 baud) on an RS-485 transceiver. DE is
;                raised LEAD bit times before the first start bit and dropped one bit
;                times after the end of the last stop bit; the bus is released between
;                messages. Receiver enable is wired to /DE outside the chip.
; Host         : per message: word N (1..255 data bytes), then N words, one byte each.
; Timing       : one tick per bit (div = fclk / baud). DE rises LEAD = 2 bit times before the
;                start bit and falls 1 bit time after the end of the last stop bit.
;                Bytes of one message are back to back (the 9-tick loop is shorter than the
;                10-bit frame). Asserted in the test at 60 MHz for 115200 and 1 Mbaud.
; Oracle       : sigrok-cli uart (8N1) on TX, plus DE edges measured on the pin trace against
;                the decoded start/stop positions (test_fw_p11_uart.py).
; Spec         : TIA/EIA-485-A (driver enable timing is a system choice); UART 8N1.
.define BAUD 115200
.define LEAD 2
.config {
    out_base=14 out_count=1
    set_base=0 set_count=1
    baud=BAUD fclk=60000000
    out_shift_right=1
}
.macro frame_osr                    ; OSR = byte -> OSR = start 0, byte LSB first, stop 1
    mov isr, null
    in null, 1
    in osr, 8
    in x, 1                         ; x = 1: stop bit
    in null, 22
    mov osr, isr
.endm
    set pindirs, 1
    set pins, 0                     ; receive mode
    set x, 1
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block                      ; N
    mov y, osr
    sub y, 1
    pull block
    frame_osr                       ; first byte ready before DE rises
    set pins, 1 [LEAD - 1]          ; DE on; the start bit goes out LEAD ticks later
send:
    out line, 10
    jmp y-- more
    jmp drain
more:
    pull block
    frame_osr
    jmp send
drain:
    jmp !ltx_empty drain            ; the last stop bit has left the buffer
    set pins, 0                     ; DE off
.wrap
