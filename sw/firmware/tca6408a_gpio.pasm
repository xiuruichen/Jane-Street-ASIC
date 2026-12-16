; TCA6408A 8-bit I2C GPIO expander: direction, polarity, output set / clear / toggle with a shadow copy
; of the output register, and an input read.
;
; Instructions : 93 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words this engine
;                pushes are i2c_ctrl commands. The ACK results and the bytes read collect in engine 1's RX ring.
; Protocol     : slave 0x20 (ADDR pin low). Registers: 0 input, 1 output, 2 polarity inversion, 3 configuration
;                (1 = input). config and polarity: START, 0x40, register, value, STOP. set, clear and toggle
;                change the shadow output register held in Y (power-on 0xFF, as in the device) and write it:
;                START, 0x40, 0x01, shadow, STOP. read: START, 0x40, 0x00, repeated START, 0x41, one read
;                with NACK, STOP.
; Host         : TX words: operation (0 config, 1 polarity, 2 set bits, 3 clear bits, 4 toggle bits, 5 read
;                inputs), then for operations 0 to 4 one operand word (the value or the bit mask).
; Timing       : none of its own (i2c_ctrl: 100 kHz default).
; Oracle       : a TCA6408A device model written from the data sheet (four registers with the power-on values
;                input = pins, output 0xFF, polarity 0x00, configuration 0xFF; pointer; polarity inversion
;                applied to the input read) that sees only the bus, plus sigrok-cli i2c + tca6408a.
; Spec         : Texas Instruments TCA6408A data sheet.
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
.macro regwrite reg                 ; START, 0x40, register, the next TX word, STOP follows at stop
    startc
    set x, 0x40
    wr
    set x, \reg
    wr
    pull block
    mov x, osr
    wr
.endm
.macro stopc
    set x, 0x400
    mov isr, x
    push block
.endm
    set y, 0xFF                     ; shadow output register, power-on value
.wrap_target
    pull block
    mov x, osr                      ; operation
    jmp !x do_config
    sub x, 1
    jmp !x do_polarity
    sub x, 1
    jmp !x do_set
    sub x, 1
    jmp !x do_clear
    sub x, 1
    jmp !x do_toggle
do_read:
    startc
    set x, 0x40
    wr
    set x, 0
    wr
    startc                          ; repeated START
    set x, 0x41
    wr
    set x, 0x300
    mov isr, x
    push block                      ; READ + NACK
    jmp stop
do_set:
    pull block
    mov x, osr
    or y, x
    jmp put_shadow
do_clear:
    pull block
    mov x, osr
    mov x, ~x
    and y, x
    jmp put_shadow
do_toggle:
    pull block
    mov x, osr
    xor y, x
put_shadow:
    startc
    set x, 0x40
    wr
    set x, 1
    wr
    mov x, y
    wr
    jmp stop
do_polarity:
    regwrite 2
    jmp stop
do_config:
    regwrite 3
stop:
    stopc
.wrap
