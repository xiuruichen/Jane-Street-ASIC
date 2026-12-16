; Wii Nunchuk poller: initialise the controller, then poll its six data bytes with the 3 ms pause the
; controller needs between the pointer write and the read.
;
; Instructions : 65 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words this engine
;                pushes are i2c_ctrl commands. The 6 data bytes of every poll (and the ACK results) collect
;                in engine 1's RX ring.
; Protocol     : slave 0x52. init: START, 0xA4, 0x40, 0x00, STOP. poll: START, 0xA4, 0x00 (reset the read
;                pointer), STOP, wait, START, 0xA5, six reads (ACK on five, NACK on the last), STOP.
; Host         : TX word: the number of polls (1 or more). The engine initialises once at start-up and
;                again after every host word of 0 polls.
; Timing       : the engine tick is 1 us (div 60). The pause between the pointer write and the read is
;                3000 ticks of TMR, counted from the moment the STOP command is queued, so the bus idles
;                for at least 2.7 ms (the command queue holds up to a few frames of backlog). i2c_ctrl: 100 kHz.
; Oracle       : sigrok-cli i2c + nunchuk (init and the stick, accelerometer and button summary) and a
;                Nunchuk device model that returns a different six-byte frame for every poll and logs the
;                bus; the gap between the pointer STOP and the read START is measured from the trace.
; Spec         : Nunchuk register map as documented by the community (no formal spec); the sigrok decoder
;                is the reference for the byte layout.
.define DELAY 3000
.config {
    div=60
    out_shift_right=1 in_shift_right=0
}
.macro wr                           ; push the i2c_ctrl WRITE word for the byte in x
    add x, 256
    mov isr, x
    push block
.endm
.macro startc
    mov isr, null
    push block                      ; command 0 = START
.endm
.macro stopc
    set x, 0x400
    mov isr, x
    push block
.endm
.macro readack
    set x, 0x200
    mov isr, x
    push block                      ; READ + ACK
.endm
.macro pause
    setr tmr, DELAY
\@w:
    jmp tmr_z \@d
    jmp \@w
\@d:
.endm
init:
    startc
    set x, 0xA4
    wr
    set x, 0x40
    wr
    set x, 0
    wr
    stopc
.wrap_target
    pull block
    mov y, osr                      ; number of polls
    jmp !y init
    sub y, 1                        ; the first poll runs before the loop test
poll:
    startc
    set x, 0xA4
    wr
    set x, 0
    wr                              ; reset the read pointer
    stopc
    pause
    startc
    set x, 0xA5
    wr
    readack
    readack
    readack
    readack
    readack
    set x, 0x300
    mov isr, x
    push block                      ; READ + NACK (the sixth byte)
    stopc
    jmp y-- poll
.wrap
