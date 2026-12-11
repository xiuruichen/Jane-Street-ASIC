; SAE J1708 message transmitter: bus-idle arbitration by priority, appended checksum.
;
; Instructions : 66 (of 256)
; Engines/pins : 1 engine. TX = P14 (SET/OUT pin, idle high), RX = P11 (bus sense, in_base).
;                Transceiver (RS-485 type) is outside the chip.
; Protocol     : 9600 baud 8N1, LSB first. A node may start a message when the bus has been idle
;                (line high) for 10 bit times plus 2 bit times for each priority step below 1
;                (priority 1 = highest, 8 = lowest). The last byte of a message is the checksum:
;                the two's complement of the 8-bit sum of all message bytes, so the sum of the
;                whole message is 0 mod 256.
; Host         : word 1 = priority (1..8), then one word per message byte (MID, parameters), the
;                last one with bit 8 set. The firmware appends the checksum byte.
; Timing       : tick = half a bit time (ticks_per_bit=2); every bit is two ticks (OUT PINS plus
;                one spare instruction). The idle wait is TMR = 20 + 4 * (priority - 1) ticks
;                (10 bit times plus 2 per priority step) in a WAIT with timeout that restarts
;                whenever the line is seen low. The start bit follows the end of the idle time
;                by 2 to 5 bit times of set-up and loop latency (measured), never earlier.
;                Between characters the stop bit lasts 2 bit times, before the checksum byte
;                5 bit times (J1708 only ends a message after 10 idle bit times).
; Limits       : no collision detection on the sent bits (a node that loses arbitration on the
;                wire keeps transmitting; J1708 requires an abort).
; Oracle       : sigrok-cli uart (9600 8N1) on the TX pin; checksum rule and idle timing
;                asserted from the pin trace (test_fw_p11_uart.py).
; Spec         : SAE J1708 (Oct. 1993, rev. 2008) sections on bus access and message format.
.define BAUD 9600
.config {
    out_base=14 out_count=1
    set_base=14 set_count=1
    in_base=11
    baud=BAUD ticks_per_bit=2 fclk=60000000
    out_shift_right=1
}
    set pins, 1
    set pindirs, 1
.wrap_target
    pull block                      ; priority
    mov x, osr
    sub x, 1                        ; x = priority - 1 (0..7)
    mov isr, x
retry:
    jtab tbl, 0, 3                  ; one idle-time entry per priority
tbl:
    jmp p0
    jmp p1
    jmp p2
    jmp p3
    jmp p4
    jmp p5
    jmp p6
    jmp p7
p0: setr tmr, 20
    jmp w
p1: setr tmr, 24
    jmp w
p2: setr tmr, 28
    jmp w
p3: setr tmr, 32
    jmp w
p4: setr tmr, 36
    jmp w
p5: setr tmr, 40
    jmp w
p6: setr tmr, 44
    jmp w
p7: setr tmr, 48
w:
    wait 0 pin 0 timeout go         ; line low: restart the idle count
    jmp retry
go:
    set y, 0                        ; running checksum
more:
    pull block
    mov isr, osr                    ; keep the word (bit 8 = last, bit 9 = checksum byte)
send:
    set pins, 0 [1]                 ; start bit
    out pins, 1                     ; data bit 0, the spare tick does the bookkeeping
    mov x, isr
    out pins, 1
    add y, x                        ; the flag bits are above bit 7: no effect mod 256
    out pins, 1
    and x, 0x300
    out pins, 1
    nop
    out pins, 1
    nop
    out pins, 1
    nop
    out pins, 1
    nop
    out pins, 1
    nop
    set pins, 1                     ; stop bit
    jmp !x more
    mov x, isr
    and x, 0x200
    jmp !x chk                      ; last data byte sent: now the checksum
    jmp fin
chk:
    mov x, ~y
    add x, 1
    and x, 255                      ; two's complement of the sum
    or x, 0x200                     ; marks the checksum byte
    mov osr, x
    mov isr, x
    jmp send
fin:
    nop [1]                         ; stop bit of the checksum byte (2 ticks since the SET)
.wrap
