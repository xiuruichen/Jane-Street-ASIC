; EDID read over DDC2B / E-DDC: read a block of the display's EDID with an optional segment pointer.
;
; Instructions : 46 (of 256)
; Engines/pins : 2 engines. Engine 0 (this program) has no pins. Engine 1 runs i2c_ctrl.pasm
;                (SCL = P0, SDA = P1); the host sets rx_dest = 1 on engine 0, so the words this engine
;                pushes are i2c_ctrl commands. The bytes read (and the ACK results) collect in engine 1's RX ring.
; Protocol     : EDID at address 0x50 (write 0xA0, read 0xA1). With a nonzero segment: START, 0x60 (E-DDC
;                segment pointer address, write), segment, then the transfer below without a STOP in between.
;                transfer: START, 0xA0, offset, repeated START, 0xA1, N reads (ACK on all but the last), STOP.
; Host         : TX words: segment (0 = none, 1 to 127), offset (0 to 255), byte count N (1 to 256).
; Timing       : none of its own (i2c_ctrl: 100 kHz default).
; Oracle       : sigrok-cli i2c + edid (the offset annotations and the decoded base block fields) plus an EDID
;                device model with its own offset and segment handling; the 256-byte image and its checksums are
;                built independently in the test (VESA E-EDID 1.4 layout).
; Spec         : VESA E-DDC 1.2, VESA E-EDID 1.4.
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
    push block                      ; command 0 = START (also repeated START)
.endm
.wrap_target
    pull block
    mov x, osr                      ; segment
    jmp !x no_segment
    mov y, x
    startc
    set x, 0x60
    wr
    mov x, y
    wr                              ; segment pointer
no_segment:
    startc
    set x, 0xA0
    wr
    pull block
    mov x, osr
    wr                              ; offset
    startc                          ; repeated START
    set x, 0xA1
    wr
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
    set x, 0x400
    mov isr, x
    push block                      ; STOP
.wrap
