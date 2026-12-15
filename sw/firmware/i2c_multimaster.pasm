; Instructions : 115 (of 256)
; Engines/pins : 1 engine. SCL = P0, SDA = P1, open drain; JMP PIN reads SDA (jmp_pin=1).
; Timing       : 100 kHz (TLOW/THIGH 11/9 ticks), same bit timing as i2c_ctrl.pasm.
; Oracle       : an independent Python multi-master bus model with a second bit-banged master (clock synchronisation by wired-AND) plus sigrok-cli i2c on the resolved bus (test_fw_i2c_multimaster.py).
; Spec         : NXP UM10204 I2C-bus specification, section 3.1.8 (arbitration and clock synchronisation)
;
; I2C controller for a multi-master bus: bus-free check before START, arbitration while it writes
; (a master that releases SDA for a 1 and sees 0 has lost and stops at once, bit by bit), clock
; synchronisation (SCL held low by another master or a stretching target delays the high phase).
; The byte write, read, repeated START and STOP follow i2c_ctrl.pasm.
;
; Protocol : the host sends command words, the firmware does all bus timing. Word = cmd << 8 | byte:
;              0 START (bus must be free) -  or BUSY (see below)
;              1 WRITE byte               -> pushes 0 = ACK, 1 = NACK, or ARB_LOST
;              2 READ byte + ACK          -> pushes the byte
;              3 READ byte + NACK         -> pushes the byte
;              4 STOP                     -
;              5 repeated START           -
;            Status words (all have bits 31:4 set so they cannot be a byte or ACK):
;              0xFFFFFFFF  clock stretch longer than TMO ticks: both lines released, command loop
;              0xFFFFFFFC  BUSY: START found SDA low, or SCL low now or falling within one SCL period (QUIET ticks): another
;                          master is using the bus. Nothing is driven. A START before that master's transfer
;                          is over costs QUIET ticks (a bus-free time).
;              0xFFFFFFF0 | y  ARB_LOST while writing: SDA read low while this master sent a 1; y = 7 minus the bit
;                          index (7 = the MSB was lost, 0 = the LSB). Both lines are already released, so the
;                          bus is free for the winner within the bit it lost.
;            After BUSY or ARB_LOST the firmware is out of the transaction: it answers every further WRITE, READ
;            with 0xFFFFFFFE and ignores STOP, until the host sends START again (retry; bus-free check applies).
; Pins     : SCL = P0, SDA = P1, open drain through PINDIRS as in i2c_ctrl.pasm. SDA is read with JMP PIN
;            (jmp_pin=1) at the middle of the SCL high phase, SCL with WAIT GPIO 0.
; Config   : .define SCL_HZ, TLOW, THIGH (>= 6), TMO as in i2c_ctrl.pasm.
; Timing   : SCL low TLOW ticks, high THIGH ticks, like i2c_ctrl (an arbitration check does not change the clock).
;            SDA changes 3 ticks after SCL fell (one tick later than i2c_ctrl: out + mov pindirs).
; Features : arbitration by JMP PIN against the driven bit held in X, WAIT + TMR clock sync / stretch,
;            JTAB dispatch (two tables), BUSY and lost states.
; Cost     : see docs/protocols.md. Limit: arbitration is checked on written bits only (address and data), not on
;            START/STOP collisions or the ACK bit, and a read master does not check.
.define SCL_HZ 100000
.define TLOW 11
.define THIGH 9
.define TMO 3000
.define QUIET TLOW + THIGH + 2      ; ticks SCL must stay high before a START (a master mid-transfer pulls it low)

.config {
    set_base=0 set_count=1
    out_base=1 out_count=1
    in_base=1
    jmp_pin=1
    baud=SCL_HZ ticks_per_bit=TLOW+THIGH fclk=60000000
    out_shift_right=0 in_shift_right=0
}
    set pins, 0                     ; SCL value 0 (never changes)
    mov pins, null                  ; SDA value 0 (never changes)
    set pindirs, 0                  ; release SCL
    mov pindirs, null               ; release SDA
.wrap_target
cmd:
    pull block
    mov isr, osr                    ; command code to ISR[10:8] for JTAB
    jtab ctable, 8, 3
ctable:
    jmp c_start
    jmp c_write
    jmp c_read_ack
    jmp c_read_nack
    jmp c_stop
    jmp c_rstart
    jmp cmd
    jmp cmd

c_start:                            ; from idle: SDA must be high and SCL must stay high for QUIET ticks
    jmp pin quiet                   ; SDA high so far
    jmp busy                        ; SDA low: another master owns the bus
quiet:
    setr tmr, QUIET
    wait 0 gpio 0 timeout free      ; SCL low now or within one SCL period: a transfer is going on
    jmp busy
free:
    setr tmr, TMO
    nop [THIGH - 1]                 ; setup (tSU;STA), THIGH+2 ticks
    mov pindirs, ~null [THIGH]      ; SDA falls while SCL high = START; hold (tHD;STA)
    set pindirs, 1                  ; SCL low
    jmp cmd

c_rstart:                           ; repeated START: SCL is low, this master owns the bus
    mov pindirs, null [TLOW - 2]    ; release SDA
    setr tmr, TMO
    set pindirs, 0                  ; release SCL
    wait 1 gpio 0 timeout err       ; clock synchronisation / stretching
    nop [THIGH - 1]
    mov pindirs, ~null [THIGH]      ; START
    set pindirs, 1                  ; SCL low
    jmp cmd

c_write:
    out null, 24                    ; byte -> OSR[31:24], MSB first
    mov osr, ~osr                   ; output-enable = not data (0 -> drive low)
    set y, 7
wbit:
    out x, 1                        ; x = output-enable of this bit: 1 = drive low (data 0), 0 = released (data 1)
    mov pindirs, x                  ; SDA = data bit (SCL is low)
    setr tmr, TMO [TLOW - 5]        ; low time, reload the stretch timer
    set pindirs, 0                  ; SCL released
    wait 1 gpio 0 timeout err       ; clock synchronisation: waits while another master holds SCL low
    jmp x-- drv                     ; driving low: nothing to check
    jmp pin ok                      ; released and SDA high: still the bus master
    jmp lost                        ; released but SDA low: arbitration lost
ok:
    nop [THIGH - 5]                 ; high time
bit_end:
    set pindirs, 1                  ; SCL low
    jmp y-- wbit
    mov isr, null
    mov pindirs, null               ; release SDA for the ACK bit
    setr tmr, TMO [TLOW - 4]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    in pins, 1 [THIGH - 3]          ; sample ACK (0 = ACK) while SCL is high
    set pindirs, 1
    push block
    jmp cmd
drv:
    nop [THIGH - 5]                 ; same high time as the other branch
    jmp bit_end

c_read_ack:
    set y, 0
    jmp rd
c_read_nack:
    set y, 1
rd:
    mov isr, null
    mov pindirs, null               ; SDA released: the target drives it
    set x, 7
rbit:
    setr tmr, TMO [TLOW - 2]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    in pins, 1 [THIGH - 3]          ; sample SDA, hold high time
    set pindirs, 1
    jmp x-- rbit
    jmp !y r_ack
    jmp r_clk                       ; NACK: SDA stays released
r_ack:
    mov pindirs, ~null              ; ACK: drive SDA low
r_clk:
    setr tmr, TMO [TLOW - 3]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]
    set pindirs, 1
    mov pindirs, null               ; release SDA
    push block                      ; byte in ISR[7:0]
    jmp cmd

c_stop:
    mov pindirs, ~null [TLOW - 3]   ; SDA low while SCL is low
    setr tmr, TMO
    set pindirs, 0
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]                 ; tSU;STO
    mov pindirs, null               ; SDA rises while SCL high = STOP
    nop [TLOW - 2]                  ; bus free time
.wrap

err:
    set pindirs, 0                  ; stretch timeout: release both lines
    mov pindirs, null
    mov isr, ~null
    push block                      ; 0xFFFFFFFF = bus error
    jmp cmd

busy:
    mov isr, ~null
    in null, 2                      ; 0xFFFFFFFC
    push block
    jmp lost_cmd

lost:                               ; both lines are already released: SCL before the check, SDA for the 1 that lost
    mov isr, ~null
    in y, 4                         ; 0xFFFFFFF0 | y
    push block
lost_cmd:                           ; out of the transaction: answer, do not drive
    pull block
    mov isr, osr
    jtab ltable, 8, 3
ltable:
    jmp c_start                     ; START: retry (bus-free check again)
    jmp l_ans
    jmp l_ans
    jmp l_ans
    jmp lost_cmd
    jmp lost_cmd
    jmp lost_cmd
    jmp lost_cmd
l_ans:
    mov isr, ~null
    in null, 1                      ; 0xFFFFFFFE
    push block
    jmp lost_cmd
