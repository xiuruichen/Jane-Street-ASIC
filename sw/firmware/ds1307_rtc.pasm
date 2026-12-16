; DS1307 real-time clock: set the clock and control register, or burst-read the seven time registers.
;
; Instructions : 60 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words this engine
;                pushes are i2c_ctrl commands. Read data and ACK results collect in engine 1's RX ring.
; Protocol     : write: START, 0xD0 (address 0x68, W), register pointer 0, seconds, minutes, hours, day,
;                date, month, year, control, STOP. The engine clears the clock-halt bit (bit 7 of the
;                seconds) so the oscillator runs, and forces 24-hour mode (bit 6 of the hours) with the
;                AM/PM bit clear. read: START, 0xD0, pointer 0, repeated START, 0xD1, seven reads (ACK on
;                all but the last), STOP.
; Host         : TX words: operation (0 write, 1 read); for a write the eight register words in BCD
;                (seconds, minutes, hours, day of week 1..7, date, month, year, control).
; Timing       : none of its own (i2c_ctrl: 100 kHz default).
; Oracle       : sigrok-cli i2c stacked with the ds1307 decoder (register names, "Write date/time" and
;                "Read date/time" lines) plus the I2C target model. Spec: Maxim DS1307 data sheet.
.define DIV 1
.config {
    div=DIV                         ; no timing of its own; build with DIV=2 for divider minimum 2
    out_shift_right=0 in_shift_right=0
}
.macro wr                           ; push the i2c_ctrl WRITE word for the byte in x
    add x, 256
    mov isr, x
    push block
.endm
.macro startc
    mov isr, null
    push block                      ; command 0 = START (also repeated START)
.endm
.wrap_target
    pull block
    mov y, osr                      ; operation
    startc
    set x, 0xD0
    wr                              ; address 0x68, write
    set x, 0
    wr                              ; register pointer 0
    jmp !y wpath
    startc                          ; repeated START
    set x, 0xD1
    wr                              ; address 0x68, read
    set y, 5
rl:
    set x, 0x200
    mov isr, x
    push block                      ; READ + ACK
    jmp y-- rl
    set x, 0x300
    mov isr, x
    push block                      ; READ + NACK (the seventh byte)
    jmp stop
wpath:
    pull block
    mov x, osr
    and x, 0x7F                     ; seconds: clock halt = 0 (oscillator runs)
    wr
    pull block
    mov x, osr
    wr                              ; minutes
    pull block
    mov x, osr
    and x, 0x3F                     ; hours: 24-hour mode, no AM/PM bit
    wr
    set y, 3                        ; day, date, month, year, then the control register
wl:
    pull block
    mov x, osr
    wr
    jmp y-- wl
    pull block
    mov x, osr
    wr
stop:
    set x, 0x400
    mov isr, x
    push block                      ; STOP
.wrap
