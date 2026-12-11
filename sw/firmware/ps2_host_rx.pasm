; PS/2 host: receives device-to-host frames.
;
; Instructions : 0 (filled in by test_fw_catalog)
; Engines/pins : 1 engine, input only. CLK = P0, DATA = P1 (in_base = 0, jmp_pin = 1).
; Protocol     : the device clocks 11 bits per frame (start 0, 8 data LSB first, odd
;                parity, stop 1); the host samples DATA on every falling CLK edge.
; Host         : one RX word per frame: bits 7:0 = data byte, bit 8 = parity bit,
;                bit 9 = stop bit, bit 10 = error (parity or stop bit wrong).
;                A watchdog abort (clock stuck low or high for 0.5 ms inside a frame)
;                pushes 0xFFFFFFFF. A start "bit" that is 1 is ignored as a glitch.
; Timing       : tick = 5 us (div = fclk / 200000). Works for any device clock whose
;                phases are between about 5 us and 500 us, i.e. the whole 10-16.7 kHz
;                specified range with a wide margin; the sample point is the falling
;                edge itself (data is valid 5 to 25 us earlier per the spec).
; Oracle       : sigrok-cli ps2 validates the stimulus frames (the Python device
;                model); firmware words must equal the validated bytes.
;                Spec: PS/2 interface (Chapweske).
.define FCLK 60000000

.config {
    in_base=0 jmp_pin=1
    in_shift_right=1
    baud=200000 fclk=FCLK
}
.macro rbit                         ; sample DATA at the falling clock edge into x, then ISR
    setr tmr, 100                   ; 0.5 ms watchdog per bit
    wait 0 pin 0 timeout abort
    set x, 0
    jmp !pin \@z
    set x, 1
\@z:
    in x, 1
    wait 1 pin 0 timeout abort
.endm
.macro rbitp                        ; same, and accumulate the parity in y
    setr tmr, 100
    wait 0 pin 0 timeout abort
    set x, 0
    jmp !pin \@z
    set x, 1
\@z:
    xor y, x
    in x, 1
    wait 1 pin 0 timeout abort
.endm
.wrap_target
idle:
    wait 0 pin 0                    ; falling clock edge: start bit
    jmp pin glitch                  ; a start bit must be 0
    setr tmr, 100
    wait 1 pin 0 timeout abort
    set y, 0
    rbitp
    rbitp
    rbitp
    rbitp
    rbitp
    rbitp
    rbitp
    rbitp
    rbitp                           ; parity bit (odd total of data + parity)
    rbit                            ; stop bit (x = stop level)
    jmp !x bad
    jmp !y bad
    set x, 0
    jmp emit
bad:
    set x, 1
emit:
    in x, 1                         ; error flag above the stop bit
    in null, 21
    push block
    jmp idle
glitch:
    wait 1 pin 0
    jmp idle
abort:
    mov isr, ~null
    push block
    wait 1 pin 0                    ; wait until the clock is released again
.wrap
