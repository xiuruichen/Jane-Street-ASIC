; RDM controller (ANSI E1.20 request, GET or SET): sends one request frame, turns the line around and receives
; the response with its 16-bit checksum, verifies it, and reports the result to the host.
;
; Instructions : 103 (of 256)
; Engines/pins : 1 engine. DE (driver enable, RS-485) = P13 (set bit 0), DMX/RDM data out = P14 (out pin),
;                data in = P8 (in pin, jmp pin). The 2-pin set group is P13..P14.
; Protocol     : DMX512 framing at 250 kbaud (E1.11): start bit 0, 8 data bits LSB first, 2 stop bits.
;                Request = BREAK (192 us low) + mark after break (24 us) + frame bytes (the host supplies them,
;                start code 0xCC first, checksum last). Response = no break, start code 0xCC, sub start 0x01,
;                message length L (bytes 0..L-1, sum over them), checksum = 16-bit sum of bytes 0..L-1, high
;                byte first (bytes L and L+1).
; Method       : one tick = 0.5 us (div 30), 8 ticks per bit. Request: bit-bang on OUT PINS. Response: first
;                sample 12 ticks after the start edge, then every 8 ticks; each byte is resynchronised on its
;                start edge (wait), the 16 stop-bit ticks leave slack for the per-byte bookkeeping.
;                The response sum is accumulated in Y, the remaining byte count is kept in OSR.
; Host         : request: first word = number of frame bytes N, then N words (low 8 bits each).
;                Result: one word per received byte (0..255), then the two checksum bytes, then a status word:
;                0x200 checksum good, 0x201 checksum bad, 0x100 no response (timeout), 0x101 framing error.
; Timing       : response timeout 3000 us (the responder must answer within 2 ms, E1.20 Table 3-4,
;                via the OLA transceiver_timing.h constants). Break 192 us and mark 24 us for the request
;                (E1.11 range for RDM: break 176-352 us, mark 12-88 us, TeensyDMX break-timing notes).
; Oracle       : sigrok-cli dmx512 decodes the request; the test's own RDM responder and decoder build and
;                check the response from the spec numbers above. Sources: see the test module docstring.
.define FCLK 60000000
.define BRK_LOOPS 11                ; break = (BRK_LOOPS + 1) * 32 = 384 ticks = 192 us
.define RESP_T 6000                 ; response timeout in ticks (3000 us)

.config {
    in_base=8 jmp_pin=8
    out_base=14 out_count=1
    set_base=13 set_count=2
    in_shift_right=1 out_shift_right=1
    baud=250000 fclk=FCLK ticks_per_bit=8
}
    set pins, 2                     ; DE low (receive), P14 high (idle)
    set pindirs, 3
.wrap_target
    pull block                      ; number of frame bytes N
    mov y, osr
    sub y, 1                        ; the byte loop runs N times
    set pins, 1                     ; DE high, P14 low: break
    set x, BRK_LOOPS
brk:
    jmp x-- brk [31]
    set pins, 3 [31]                ; mark after break: 32 + 16 = 48 ticks = 24 us
    nop [15]
bytes:
    pull block
    set pins, 1 [6]                 ; start bit: 8 ticks
    set x, 7
dbit:
    out pins, 1
    jmp x-- dbit [6]                ; 8 ticks per data bit
    set pins, 3 [15]                ; 2 stop bits: 16 ticks
    jmp y-- bytes
    set pins, 2                     ; DE low: driver off after the last stop bit
    set y, 0
    setr tmr, RESP_T
    wait 0 pin 0 timeout nores      ; start bit of the first response byte

.macro RXBODY
    set x, 7 [9]                    ; first sample 12 ticks after the start edge (centre of data bit 0)
\@bit:
    in pins, 1 [6]
    jmp x-- \@bit
    in null, 24                     ; ISR = byte, LSB in bit 0
    jmp pin \@good
    jmp frame_err
\@good:
    mov x, isr
    add y, x                        ; response sum
    push block
.endm

.macro RXRAW
    set x, 7 [9]
\@bit:
    in pins, 1 [6]
    jmp x-- \@bit
    in null, 24
    jmp pin \@good
    jmp frame_err
\@good:
.endm

    RXBODY                          ; start code
    wait 0 pin 0
    RXBODY                          ; sub start code
    wait 0 pin 0
    RXBODY                          ; message length L (in X)
    sub x, 3                        ; data bytes still to come: L - 3
    mov osr, x
data:
    mov x, osr
    jmp x-- dbody
    jmp chk
dbody:
    wait 0 pin 0
    mov osr, x
    RXBODY
    jmp data
nores:
    set x, 0x100
    jmp report
frame_err:
    set x, 0x101
    jmp report
chk:
    wait 0 pin 0
    RXRAW                           ; checksum high byte
    mov osr, isr
    push block
    wait 0 pin 0
    RXRAW                           ; checksum low byte
    mov x, isr
    push block
    in x, 8                         ; ISR = L << 24
    mov x, osr                      ; X = H
    in x, 8                         ; ISR = (L << 16) | (H << 24)
    in null, 16                     ; ISR = (H << 8) | L
    mov x, isr
    and y, 0xFFFF                   ; computed 16-bit sum
    xor x, y                        ; X = 0 when the checksum matches
    jmp !x good
    set x, 0x201
    jmp report
good:
    set x, 0x200
report:
    mov isr, x
    push block
done:
    nop
.wrap
