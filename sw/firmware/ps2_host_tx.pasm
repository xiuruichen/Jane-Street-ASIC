; PS/2 host: sends a command byte to the device (request-to-send sequence).
;
; Instructions : 0 (filled in by test_fw_catalog)
; Engines/pins : 1 engine. CLK = P0 (SET group), DATA = P1 (OUT group), both open
;                drain (PINDIRS 1 = pull low, 0 = release); both are also read back
;                through in_base = 0.
; Protocol     : (Chapweske) 1 pull CLK low >= 100 us, 2 pull DATA low, 3 release CLK
;                (the device now generates the clock), 4 per bit: wait CLK low, put the
;                bit on DATA, wait CLK high; 8 data bits LSB first then odd parity;
;                5 release DATA, wait for the device ACK (DATA low), wait CLK low,
;                wait for the device to release DATA and CLK.
; Host         : one TX word per command byte; one RX word per command: 1 = acked,
;                0 = no device clock within 10 ms (the bus is released).
; Timing       : tick = 5 us. CLK low for 125 us at request-to-send; the data bit
;                changes while CLK is low, so it follows every device clock rate.
; Oracle       : self-oracle: a Python PS/2 device model written from the Chapweske
;                spec (sigrok's ps2 decoder only supports device-to-host frames).
.define FCLK 60000000

.config {
    set_base=0 set_count=1
    out_base=1 out_count=1
    in_base=0
    out_shift_right=1
    baud=200000 fclk=FCLK
}
.macro hbit                         ; one data bit from OSR, parity into x
    setr tmr, 2000
    wait 0 pin 0 timeout fail
    out y, 1
    xor x, y
    mov pindirs, ~y
    wait 1 pin 0 timeout fail
.endm
    set pins, 0
    mov pins, null
    set pindirs, 0
    mov pindirs, null
.wrap_target
    pull block
    set x, 1                        ; odd parity: start from 1
    set pindirs, 1 [24]             ; CLK low for 125 us
    set y, 0
    mov pindirs, ~y                 ; DATA low (request to send)
    set pindirs, 0                  ; release CLK
    hbit
    hbit
    hbit
    hbit
    hbit
    hbit
    hbit
    hbit
    setr tmr, 2000                  ; parity bit
    wait 0 pin 0 timeout fail
    mov y, x
    mov pindirs, ~y
    wait 1 pin 0 timeout fail
    mov pindirs, null               ; release DATA (stop bit = 1)
    setr tmr, 2000
    wait 0 pin 1 timeout fail       ; the device ACK pulls DATA low
    wait 0 pin 0 timeout fail       ; during the 11th clock
    wait 1 pin 1 timeout fail       ; device releases DATA
    wait 1 pin 0 timeout fail       ; and CLK
    set x, 1
    jmp report
fail:
    set pindirs, 0
    mov pindirs, null
    set x, 0
report:
    in x, 1
    in null, 31
    push block
.wrap
