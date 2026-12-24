; RDM controller (ANSI E1.20): sends one GET or SET request, turns the line around, receives the
; response, checks its 16-bit checksum and reports the result to the host.
;
; Instructions : 124 (of 256)
; Engines/pins : 1 engine. P13 = driver enable (RS-485 DE), P14 = data out, P8 = data in.
; Protocol     : DMX512 framing: 250 kbit/s, start bit 0, 8 data bits LSB first, 2 stop bits.
;                Request = break 192 us, mark 24 us, then the frame bytes. Start code 0xCC comes first,
;                the checksum last (sum of all earlier bytes, high byte first).
;                The response has the same form. Its third byte is the message length L, which counts
;                every byte before the checksum.
;                DISC_UNIQUE_BRANCH is not supported: its response has no break and is encoded differently.
; Host         : one word = number of request bytes N, then N words (byte in bits 7:0). The host supplies
;                every byte, the checksum included.
;                Result: one word per received byte, checksum included, then one status word:
;                0x200 checksum good           0x201 checksum bad
;                0x100 no response in 3 ms     0x101 bad stop bit, L below 3, or 2.1 ms without a byte
;                0x102 break too short, too long or absent        0x103 mark too short or too long
;                The program does not match the response to the request (UID, transaction number).
; Timing       : tick = 0.5 us (30 clk), 8 ticks per bit. Each byte is timed from its own start edge and
;                sampled in the middle of the bits.
;                After the status word the program waits until the line has been high for 2.1 ms, the longest
;                gap allowed inside a response. So it does not drive the line during a rejected response.
; Accepted     : response break 88 to 352 us, mark 8 to 88 us (each limit is up to 2 us wider), start of the
;                response within 3 ms, bit rate of the responder within 4 %.
; Sources      : the ANSI text was not read. Secondary sources, both read:
;                OpenLightingProject ja-rule, transceiver_timing.h, which quotes E1.20 Tables 3-1, 3-3 and
;                3-4: break and mark limits at a receiver, 2.1 ms between bytes, 3 ms lost-response time,
;                responder delay 176 us to 2 ms, 1.3 ms break to break. It gives the 8 us minimum mark
;                for responders only; using it for a controller is our assumption.
;                TeensyDMX extras/break-timing.md: a sender's RDM break is 176 to 352 us, its mark 12 to 88 us.
;                ja-rule rdm_handler.c and rdm_model.h: GET and SET responses start with a break.
; Oracle       : sw/tests/test_fw_rdm_controller.py, a responder model and a wire decoder in Python.
.define FCLK 60000000
.define BRK_LOOPS 11                ; request break = (BRK_LOOPS + 1) * 32 = 384 ticks = 192 us
.define RESP_T 6000                 ; response timeout in ticks (3000 us)
.define QUIET_T 4200                ; line high this long before the next request (2.1 ms)
.define BYTE_T 4200                 ; byte timeout in ticks (2.1 ms)

.config {
    in_base=8 jmp_pin=8
    out_base=14 out_count=1
    set_base=13 set_count=2
    in_shift_right=1 out_shift_right=1
    baud=250000 fclk=FCLK ticks_per_bit=8
}
    set pins, 2                     ; DE low (receive), P14 high (idle)
    set pindirs, 3
top:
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
    wait 0 pin 0 timeout nores      ; line falls: the response break (or a start bit, if there is no break)
    setr tmr, 173                   ; 88 us with the instructions around it
    wait 1 pin 0 timeout brk_min_ok ; still low after 88 us: long enough
    jmp st_brk                      ; rose earlier: a short break, or a start bit
brk_min_ok:
    setr tmr, 530                   ; 352 us in total
    wait 1 pin 0 timeout st_brk
    setr tmr, 13                    ; 8 us
    wait 0 pin 0 timeout mab_min_ok ; still high after 8 us: long enough
    jmp st_mab
mab_min_ok:
    setr tmr, 162                   ; 88 us in total
    wait 0 pin 0 timeout st_mab     ; the falling edge is the first start bit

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

.macro WAITBYTE
    setr tmr, BYTE_T
    wait 0 pin 0 timeout frame_err  ; start bit of the next byte, or a truncated frame
.endm

    RXBODY                          ; start code
    WAITBYTE
    RXBODY                          ; sub start code
    WAITBYTE
    RXBODY                          ; message length L (in X)
    sub x, 3                        ; bytes still to come before the checksum; below 0 it is a huge
    jmp x-- data                    ; number, and the byte timeout ends the response
    jmp chk
data:
    mov osr, x
    WAITBYTE
    RXBODY
    mov x, osr
    jmp x-- data
    jmp chk
nores:
    set x, 0x100
    jmp report
frame_err:
    set x, 0x101
    jmp report
st_brk:
    set x, 0x102
    jmp report
st_mab:
    set x, 0x103
    jmp report
chk:
    WAITBYTE
    RXRAW                           ; checksum high byte
    mov osr, isr
    push block
    WAITBYTE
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
quiet:
    setr tmr, QUIET_T
    wait 0 pin 0 timeout top        ; high for the whole time: ready for the next request
    jmp quiet                       ; low: start the time again
