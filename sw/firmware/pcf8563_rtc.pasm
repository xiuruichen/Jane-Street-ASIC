; PCF8563 / RTC8564 real-time clock: set the clock (control registers and the seven time registers), or
; burst-read the seven time registers.
;
; Instructions : 85 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words this engine
;                pushes are i2c_ctrl commands. Read data and ACK results collect in engine 1's RX ring.
; Protocol     : slave 0x51 (write 0xA2, read 0xA3). write: START, 0xA2, register pointer 0, control 1 = 0,
;                control 2 = 0, then seconds, minutes, hours, days, weekdays, months, years (registers 2 to 8),
;                STOP. The engine clears the voltage-low flag (bit 7 of the seconds) and the unused high bits
;                of the minutes, hours and days. read: START, 0xA2, pointer 2, repeated START, 0xA3, seven reads
;                (ACK on all but the last), STOP.
; Host         : TX words: operation (0 write, 1 read); for a write the seven time registers in BCD.
; Timing       : none of its own (i2c_ctrl: 100 kHz default).
; Oracle       : sigrok-cli i2c stacked with the rtc8564 decoder ("Write date/time" and register lines), plus a
;                PCF8563 device model written from the data sheet (register pointer with auto-increment).
; Spec         : NXP PCF8563 data sheet.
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
.macro wrhost mask                  ; write the next TX word masked with 'mask'
    pull block
    mov x, osr
    and x, \mask
    wr
.endm
.wrap_target
    pull block
    mov y, osr                      ; operation
    startc
    set x, 0xA2
    wr                              ; address 0x51, write
    jmp !y wpath
    set x, 2
    wr                              ; register pointer 2 (seconds)
    startc                          ; repeated START
    set x, 0xA3
    wr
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
    set x, 0
    wr                              ; register pointer 0
    set x, 0
    wr                              ; control 1: normal mode, clock running
    set x, 0
    wr                              ; control 2: no alarm or timer interrupts
    wrhost 0x7F                     ; seconds: VL = 0
    wrhost 0x7F                     ; minutes
    wrhost 0x3F                     ; hours
    wrhost 0x3F                     ; days
    wrhost 0x07                     ; weekdays
    wrhost 0x9F                     ; months with the century bit
    wrhost 0xFF                     ; years
stop:
    set x, 0x400
    mov isr, x
    push block                      ; STOP
.wrap
