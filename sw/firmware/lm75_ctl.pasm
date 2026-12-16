; LM75 temperature sensor access: read the temperature, set the register pointer, write the
; configuration register, write the T_OS and T_HYST limits from signed half-degree values.
;
; Instructions : 97 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words this engine
;                pushes are i2c_ctrl commands. Read data and ACK results collect in engine 1's RX ring.
; Protocol     : slave address 1001 A2 A1 A0. read: START, address with R, N bytes (ACK on all but the
;                last), STOP, from the register the pointer selects. pointer: START, address with W,
;                pointer byte (0 temperature, 1 configuration, 2 T_HYST, 3 T_OS), STOP. config: START,
;                address W, 0x01, byte, STOP. limit: START, address W, pointer (2 or 3), high byte, low
;                byte, STOP, where the 9-bit two's complement value in units of 0.5 C becomes the 16-bit
;                register (value << 7): the high byte is value[8:1], the low byte is value[0] << 7.
; Host         : TX words: operation (0 read, 1 pointer, 2 config, 3 limit), then the device select
;                bits A2 A1 A0, then for a read the byte count (1 or 2), for a pointer the pointer byte,
;                for a config the configuration byte, for a limit the pointer byte and the value.
; Timing       : none of its own (i2c_ctrl: 100 kHz default).
; Oracle       : an LM75 device model written from the data sheet (register file with pointer, 16-bit
;                registers, power-on pointer 0) that replays what a target saw on the bus, plus the
;                I2C target log and sigrok-cli i2c + lm75 for the plain temperature read.
; Spec         : National Semiconductor LM75 data sheet.
.define DIV 1
.config {
    div=DIV                         ; no timing of its own; build with DIV=2 for divider minimum 2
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
.macro devsel base                  ; pull the device select bits, send START and the address byte
    pull block
    mov isr, osr
    in null, 1
    mov x, isr
    add x, \base
    startc
    wr
.endm
.macro stopc
    set x, 0x400
    mov isr, x
    push block
.endm
.wrap_target
    pull block
    mov y, osr                      ; operation
    jmp !y readop
    sub y, 1
    jmp !y pointer
    sub y, 1
    jmp !y config
limit:
    devsel 0x90
    pull block
    mov x, osr
    wr                              ; pointer byte (2 = T_HYST, 3 = T_OS)
    pull block                      ; 9-bit two's complement value in 0.5 C units
    out y, 1                        ; value[0]
    out x, 8                        ; value[8:1]
    wr
    mov isr, null
    in y, 1
    in null, 7
    mov x, isr                      ; value[0] << 7
    wr
    jmp stop
readop:
    devsel 0x91
    pull block
    mov y, osr
    sub y, 1                        ; y = N - 1
rl:
    jmp !y rlast
    set x, 0x200
    mov isr, x
    push block                      ; READ + ACK
    sub y, 1
    jmp rl
rlast:
    set x, 0x300
    mov isr, x
    push block                      ; READ + NACK
    jmp stop
pointer:
    devsel 0x90
    pull block
    mov x, osr
    wr
    jmp stop
config:
    devsel 0x90
    set x, 1
    wr
    pull block
    mov x, osr
    wr
stop:
    stopc
.wrap
