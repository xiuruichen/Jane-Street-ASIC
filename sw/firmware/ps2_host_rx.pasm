; PS/2 host: receives device-to-host frames.
;
; Instructions : 95 (of 256)
; Engines/pins : 1 engine, input only. CLK = P0, DATA = P1 (in_base = 0, jmp_pin = 1).
; Protocol     : the device clocks 11 bits per frame (start 0, 8 data LSB first, odd
;                parity, stop 1); the host samples DATA on every falling CLK edge.
; Host         : one RX word per frame: bits 7:0 = data byte, bit 8 = parity bit,
;                bit 9 = stop bit, bit 10 = error (parity or stop bit wrong).
;                A watchdog abort (clock stuck low or high for 0.5 ms inside a frame)
;                pushes 0xFFFFFFFF. A host may hold the clock low for any time after a frame (it does so
;                to stop the keyboard while it is busy): the word is pushed at the sample of the stop
;                bit, so that time is not part of the frame. A start "bit" that is 1 is ignored as a glitch.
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
.macro rbitp                        ; sample DATA at the falling clock edge into x, the parity in y and the ISR
    setr tmr, 100                   ; 0.5 ms watchdog per bit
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
    wait 1 pin 0                    ; clock released, after a frame, an abort or a host inhibit
    wait 0 pin 0                    ; falling clock edge: start bit
    jmp pin idle                    ; a start bit must be 0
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
    setr tmr, 100                   ; stop bit (x = stop level): do not wait for its rising edge
    wait 0 pin 0 timeout abort
    set x, 0
    jmp !pin stop
    set x, 1
stop:
    in x, 1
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
abort:
    mov isr, ~null
    push block
.wrap
