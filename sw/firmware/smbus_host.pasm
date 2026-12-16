; Instructions : 154 (of 256)
; Engines/pins : 1 engine. SCL = P0, SDA = P1 (open drain), SMBALERT# = P9 (input, active low).
; Timing       : 100 kHz (TLOW/THIGH 11/9 ticks of 30 clks), clock-low timeout 30 ms, UM10204 and SMBus minimums measured on the trace.
; Oracle       : Python I2C targets, a Python alert device with bitwise arbitration on the ARA byte, sigrok-cli i2c (test_fw_smbus_host.py).
; Spec         : SMBus 3.0 (alert response address 0x0C, tTIMEOUT 25 to 35 ms), NXP UM10204 timing
;
; SMBus host: the command set of i2c_ctrl.pasm plus two SMBus features that run without the host.
;
; Protocol : the host sends command words, the firmware does all bus timing. Word = cmd << 8 | byte:
;              0 START   1 WRITE byte -> 0 = ACK, 1 = NACK   2 READ byte + ACK -> byte   3 READ byte + NACK -> byte
;              4 STOP
;            1. Alert response. While SMBALERT# is low and the bus is idle (SCL high, which is true after a STOP and
;               false from START to STOP, so a host transaction is never cut in), the firmware runs the whole
;               alert response itself: START, address 0x19 (0x0C read), read one byte with ACK, STOP. It pushes
;               0x100 | byte, where byte is the address of the device that won the arbitration on the ARA byte (the
;               device with the lowest address, the others stay asserted and are answered by the next response).
;               If nobody ACKs 0x19 it pushes 0xFFFFFFFB and waits up to 10 ms for SMBALERT# to go high before it
;               looks again. Alert responses queue behind host words that are already in the FIFO only in the sense
;               that the host word is taken the next time the bus is idle.
;            2. Clock-low timeout. A stretch (SCL held low by a target) longer than TMO ticks (30 ms, inside the
;               25 to 35 ms tTIMEOUT window) releases both lines, pushes 0xFFFFFFFF and returns to the command loop.
; Pins     : as i2c_ctrl.pasm; SMBALERT# is jmp_pin = 9.
; Timing   : the same bit timing as i2c_ctrl.pasm (macros below hold its sequences).
.define SCL_HZ 100000
.define TLOW 11
.define THIGH 9
.define TMO 60000
.define BACKOFF 20000

.config {
    set_base=0 set_count=1
    out_base=1 out_count=1
    in_base=1 jmp_pin=9
    baud=SCL_HZ ticks_per_bit=TLOW+THIGH fclk=60000000
    out_shift_right=0 in_shift_right=0
}

.macro START_SEQ                    ; from idle (SCL/SDA high) or after a byte (SCL low)
    mov pindirs, null [TLOW - 2]    ; release SDA
    setr tmr, TMO
    set pindirs, 0                  ; release SCL
    wait 1 gpio 0 timeout err       ; clock stretching
    nop [THIGH - 1]                 ; setup (tSU;STA), THIGH+2 ticks
    mov pindirs, ~null [THIGH]      ; SDA falls while SCL high = START; hold (tHD;STA)
    set pindirs, 1                  ; SCL low
.endm

.macro WRITE_SEQ                    ; byte in OSR[7:0]; leaves the ACK bit (0 = ACK) in ISR bit 0
    out null, 24                    ; byte -> OSR[31:24], MSB first
    mov osr, ~osr                   ; output-enable = not data (0 -> drive low)
    set x, 7
wbit\@:
    out pindirs, 1                  ; SDA = data bit (SCL is low)
    setr tmr, TMO [TLOW - 4]        ; low time, reload the stretch timer
    set pindirs, 0                  ; SCL released
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]                 ; high time
    set pindirs, 1                  ; SCL low
    jmp x-- wbit\@
    mov isr, null
    mov pindirs, null               ; release SDA for the ACK bit
    setr tmr, TMO [TLOW - 4]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    in pins, 1 [THIGH - 3]          ; sample ACK (0 = ACK) while SCL is high
    set pindirs, 1
.endm

.macro READ_SEQ                     ; Y = 0: ACK the byte, Y = 1: NACK; leaves the byte in ISR[7:0]
    mov isr, null
    mov pindirs, null               ; SDA released: the target drives it
    set x, 7
rbit\@:
    setr tmr, TMO [TLOW - 2]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    in pins, 1 [THIGH - 3]          ; sample SDA, hold high time
    set pindirs, 1
    jmp x-- rbit\@
    jmp !y rack\@
    jmp rclk\@                      ; NACK: SDA stays released
rack\@:
    mov pindirs, ~null              ; ACK: drive SDA low
rclk\@:
    setr tmr, TMO [TLOW - 3]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]
    set pindirs, 1
    mov pindirs, null               ; release SDA
.endm

.macro STOP_SEQ
    mov pindirs, ~null [TLOW - 3]   ; SDA low while SCL is low
    setr tmr, TMO
    set pindirs, 0
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]                 ; tSU;STO
    mov pindirs, null               ; SDA rises while SCL high = STOP
    nop [TLOW - 2]                  ; bus free time
.endm

    set pins, 0                     ; SCL value 0 (never changes)
    mov pins, null                  ; SDA value 0 (never changes)
    set pindirs, 0                  ; release SCL
    mov pindirs, null               ; release SDA
.wrap_target
cmd:
    jmp pin poll                    ; SMBALERT# high: nothing to answer
    setr tmr, 0
    wait 1 gpio 0 timeout poll      ; SCL low: a host transaction is in progress
    jmp alert                       ; bus idle and SMBALERT# low
poll:
    set x, 0x500                    ; "no command" if the FIFO is empty
    pull noblock
    mov isr, osr                    ; command code to ISR[10:8] for JTAB
    jtab ctable, 8, 3
ctable:
    jmp c_start
    jmp c_write
    jmp c_read_ack
    jmp c_read_nack
    jmp c_stop
    jmp cmd                         ; 5 = no command
    jmp cmd
    jmp cmd

c_start:
    START_SEQ
    jmp cmd

c_write:
    WRITE_SEQ
    push block
    jmp cmd

c_read_ack:
    set y, 0
    jmp rd
c_read_nack:
    set y, 1
rd:
    READ_SEQ
    push block                      ; byte in ISR[7:0]
    jmp cmd

err:
    set pindirs, 0                  ; stretch timeout: release both lines
    mov pindirs, null
    mov isr, ~null
    push block                      ; 0xFFFFFFFF = bus error
    jmp cmd

c_stop:
    STOP_SEQ
.wrap

alert:                              ; alert response: START, 0x19, read one byte with ACK, STOP
    START_SEQ
    set x, 0x19
    mov osr, x
    WRITE_SEQ
    mov x, isr
    jmp !x answered                 ; somebody ACKed the alert response address
    STOP_SEQ
    set x, 4
    mov isr, ~x
    push block                      ; 0xFFFFFFFB: SMBALERT# low and nobody answers
    setr tmr, BACKOFF
    wait 1 gpio 9 timeout cmd       ; do not hammer the bus: wait for SMBALERT# or 10 ms
    jmp cmd
answered:
    set y, 0
    READ_SEQ
    STOP_SEQ
    mov x, isr
    or x, 0x100
    mov isr, x
    push block                      ; 0x100 | address byte of the alerting device
    jmp cmd
