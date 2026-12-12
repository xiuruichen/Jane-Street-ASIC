; HX711 24-bit load-cell ADC reader: wait for data ready, 24 bits, 1-3 gain/channel pulses.
;
; Instructions : 31 (of 256)
; Engines/pins : 1 engine. PD_SCK = P0 (SET PIN), DOUT = P8 (in_base, input).
; Protocol     : DOUT low means data ready. 24 PD_SCK pulses shift the two's complement result out
;                MSB first (DOUT is valid after each rising edge), then 1, 2 or 3 more pulses
;                choose the next conversion: 1 = channel A gain 128, 2 = channel B gain 32, 3 =
;                channel A gain 64. PD_SCK high for more than 60 us would power the chip down; the
;                firmware keeps it high for 3 us.
; Host         : TX word = number of extra pulses (1..3). RX word = the sign-extended 24-bit result.
; Timing       : tick = 1 us (div 60): PD_SCK high 3 us and low 3 us for the 24 data bits, high 2 us for
;                the gain pulses (limits in the data sheet: high 0.2 to 50 us, low at least 0.2 us); DOUT is sampled 2 us after the rising edge
;                (valid within 0.1 us). No timeout while DOUT stays high.
; Oracle       : self-oracle: HX711 pin model written from the data sheet (ready flag, MSB first
;                shift register, gain select by pulse count); sigrok has no HX711 decoder.
; Spec         : Avia Semiconductor HX711 data sheet, serial interface timing (T1..T4).
.config {
    set_base=0 set_count=1
    in_base=8
    div=60
    in_shift_right=0
}
    set pindirs, 1
    set pins, 0
    setr matchm, 0x80
    setr matchv, 0x80               ; MATCH tests bit 7 of the newest 16 ISR bits (the sign bit)
.wrap_target
    pull block                      ; extra pulses (kept in OSR)
    wait 0 pin 0                    ; DOUT low: data ready
    mov isr, null
    set x, 7
b8:
    set pins, 1 [1]                 ; rising edge: DOUT valid 0.1 us later
    in pins, 1                      ; 1 us after the edge
    set pins, 0 [1]
    jmp x-- b8
    set y, 0
    jmp !match pos
    set y, 1                        ; sign bit set
pos:
    set x, 15
b16:
    set pins, 1 [1]
    in pins, 1
    set pins, 0 [1]
    jmp x-- b16
    mov x, osr
    sub x, 1
gain:
    set pins, 1 [1]                 ; extra pulses select channel and gain
    set pins, 0 [1]
    jmp x-- gain
    mov x, isr                      ; 24-bit value
    mov isr, null
    jmp !y ext
    mov isr, ~null
ext:
    in x, 24                        ; sign extension: ones (or zeros) above bit 23
    push block
.wrap
