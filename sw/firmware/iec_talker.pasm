; Commodore serial (IEC) bus controller / talker: ATN command bytes and data bytes with the full handshake, EOI and device-present checks.
;
; Instructions : 145 (of 256)
; Engines/pins : 1 engine. DATA = P0, CLK = P1, ATN = P2, all open collector: a line is pulled low by making the pin an output that drives 0
;                and released by making it an input (the pull-ups are outside the chip). The firmware keeps the direction mask in Y
;                (bit 0 DATA, bit 1 CLK, bit 2 ATN; 1 = pulled low) and writes it with MOV PINDIRS.
; Protocol     : ATN low addresses the bus (command bytes such as LISTEN 0x28 and OPEN 0xF0, UNLISTEN 0x3F), ATN high sends data. For each
;                byte: the talker releases CLK; the listener releases DATA when it is ready; if the byte is the last one the talker
;                keeps CLK released until the listener answers with the EOI pulse on DATA (DATA low, then released again); the talker pulls CLK low, then for each bit
;                (LSB first) sets DATA, releases CLK for 70 us and pulls it low again; after the 8th bit the talker releases DATA and the
;                listener acknowledges by pulling it low (within 1 ms).
; Host         : one TX word per byte: bit 0 = ATN asserted, bit 1 = EOI (last byte), bits 9:2 = the byte. One RX word per byte: 0 =
;                acknowledged, 1 = no frame acknowledge within 1 ms, 2 = no device answered ATN within 1 ms (no ready within 1 ms is 1).
; Timing       : tick = 10 us (div 600 at 60 MHz). Bit setup 70 us, CLK high 70 us, a bit takes 150 us (about 6.7 kbit/s, the 1541 speed
;                is about 4 kB/s with its fast loop; the specified minimum times are met).
; Oracle       : sigrok-cli iec (bytes with ATN commands, ASCII and EOI) plus a listener model in the test (written from the IEC bus
;                description) that logs every byte with its ATN and EOI state and checks the handshake times.
.define DIV 600

.config {
    in_base=0
    out_base=0 out_count=3
    set_base=0 set_count=3
    out_shift_right=1
    div=DIV
}
.macro sendbit
    out x, 1                        ; the bit
    jmp !x \@lo
    and y, 6                        ; a 1: release DATA
    jmp \@go
\@lo:
    or y, 1                         ; a 0: pull DATA low
    nop
\@go:
    mov pindirs, y                  ; DATA is set while CLK is low
    nop [6]                         ; setup 70 us
    and y, 5
    mov pindirs, y                  ; CLK released: the listener latches DATA
    nop [6]                         ; CLK high 70 us
    or y, 2
    mov pindirs, y                  ; CLK low again
.endm
    set pins, 0
    set y, 0
    mov pindirs, y
.wrap_target
    pull block
    out x, 1                        ; the ATN flag
    jmp !x natn
    or y, 4
    mov pindirs, y                  ; ATN low
    setr tmr, 100
    wait 0 pin 0 timeout nodev      ; a listener pulls DATA low within 1 ms
    jmp atnok
natn:
    and y, 3
    mov pindirs, y                  ; ATN released
atnok:
    out x, 1                        ; the EOI flag
    and y, 5
    mov pindirs, y                  ; CLK released: ready to send
    setr tmr, 100
    wait 1 pin 0 timeout noack      ; the listener is ready for data (DATA released)
    jmp !x noeoi
    setr tmr, 100                   ; EOI: the talker keeps CLK released; after 200 us the listener pulls DATA low for 60 us or more
    wait 0 pin 0 timeout noack
    setr tmr, 100
    wait 1 pin 0 timeout noack
    jmp go
noeoi:
    nop [3]
go:
    or y, 2
    mov pindirs, y                  ; CLK low: the byte follows
    nop [3]
    sendbit
    sendbit
    sendbit
    sendbit
    sendbit
    sendbit
    sendbit
    sendbit
    and y, 6
    mov pindirs, y                  ; DATA released after the 8th bit
    setr tmr, 100
    wait 0 pin 0 timeout noack      ; frame handshake: the listener pulls DATA low
    set x, 0
    jmp report
noack:
    set x, 1
    jmp fail
nodev:
    set x, 2
fail:
    set y, 0
    mov pindirs, y                  ; release the whole bus after an error
report:
    mov isr, x
    push block
.wrap
