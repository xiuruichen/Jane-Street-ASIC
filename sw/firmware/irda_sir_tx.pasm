; IrDA SIR transmitter: UART 8N1 with 3/16 bit-time return-to-zero pulses for 0 bits.
;
; Instructions : 17 (of 256)
; Engines/pins : 1 engine. TX = P14 (SET pin, high = IR LED on). The driver and LED are outside
;                the chip.
; Protocol     : IrDA SIR physical layer: asynchronous 8N1 frame, LSB first. A 0 bit (including
;                the start bit) is a pulse of 3/16 of the bit time at the start of the bit
;                slot; a 1 bit is no pulse. Default 115200 baud (pulse 1.63 us nominal; the
;                IrDA limits at 115.2 kbit/s are 1.41 to 2.23 us), 9600 baud also tested
;                (pulse 19.5 us nominal).
; Host         : one word per byte (low 8 bits).
; Timing       : tick = 1/16 bit time (ticks_per_bit=16, fractional divider, 32.55 clks at
;                115200). Every bit is exactly 16 ticks: pulse 3 ticks, rest 13; the stop bit
;                is 16 idle ticks, the byte-to-byte set-up adds a few ticks of idle (a longer
;                stop, which the receiver cannot tell from line idle).
; Oracle       : pulse widths and bit periods asserted on the pin trace at 60 MHz; the pulse
;                train is converted back into a UART waveform (pulse = 0 bit) that sigrok-cli
;                uart decodes (no IrDA decoder in sigrok: the conversion is a self-oracle).
; Spec         : IrDA Serial Infrared Physical Layer Link Specification v1.4, section 5 (SIR,
;                3/16 pulse); UART framing 8N1.
.define BAUD 115200
.config {
    set_base=14 set_count=1
    baud=BAUD ticks_per_bit=16 fclk=60000000
    out_shift_right=1
}
    set pindirs, 1
    set pins, 0
.wrap_target
    pull block
    mov isr, null
    in null, 1                      ; start bit 0
    in osr, 8
    in null, 23
    mov osr, isr
    set y, 8                        ; start bit + 8 data bits
loop:
    out x, 1
    jmp !x zero
    nop [12]                        ; 1 bit: no pulse
cnt:
    jmp y-- loop
    nop [15]                        ; stop bit: 16 idle ticks
.wrap
zero:                               ; outside the wrap range, reached only by JMP
    set pins, 1 [2]                 ; 3/16 pulse
    set pins, 0 [8]
    jmp cnt
