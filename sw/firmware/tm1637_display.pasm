; TM1637 LED display driver, 2-wire serial: START, bytes with ACK, STOP.
;
; Instructions : 23 (of 256)
; Engines/pins : 1 engine. CLK = P0 (SET PINS, push-pull), DIO = P1 (open drain: PINDIRS drives it
;                low, releasing it lets the external pull-up and the TM1637 ACK act).
; Protocol     : START = DIO falling while CLK is high; bytes LSB first, DIO changes while CLK is
;                low and is read by the chip on the CLK rising edge; after the 8th falling edge
;                the TM1637 pulls DIO low (ACK) until the 9th falling edge; STOP = DIO rising
;                while CLK is high. A display update is three transactions: data command 0x40
;                (auto increment), address command 0xC0 + data bytes, display control 0x88
;                (on) | brightness 0-7.
; Host         : per transaction: word N (bytes), then N byte words. RX: one word per byte, the
;                sampled ACK bit (0 = acknowledged).
; Timing       : tick = 1 us; CLK high 4 us, low 4 us (125 kHz; the TM1637 allows up to 500 kHz
;                and needs CLK pulses of at least 400 ns); DIO changes 2 us after CLK falls;
;                START and STOP hold 4 us. Asserted in the test at 60 MHz.
; Oracle       : self-oracle: a TM1637 pin model (START/STOP detect, bit-level byte decoder, ACK
;                driver) written from the data sheet; sigrok has no TM1637 decoder.
; Spec         : Titan Micro TM1637 data sheet (2-wire serial interface, command set).
.config {
    set_base=0 set_count=2
    out_base=1 out_count=1
    in_base=1
    div=60
    out_shift_right=1 in_shift_right=0
}
    set pins, 1                     ; CLK high, DIO value 0 (only driven through PINDIRS)
    set pindirs, 1                  ; CLK output, DIO released
.wrap_target
    pull block                      ; N
    mov y, osr
    sub y, 1
    set pindirs, 3 [3]              ; START: DIO falls while CLK is high, held 4 us
    set pins, 0 [1]                 ; CLK low
byte:
    pull block
    mov osr, ~osr                   ; a 1 bit must release DIO (direction 0), a 0 bit drives it low
    set x, 7
bit:
    out pindirs, 1 [1]              ; DIO changes 2 us after CLK fell
    set pins, 1 [3]                 ; CLK high 4 us
    set pins, 0 [1]
    jmp x-- bit
    set pindirs, 1 [1]              ; release DIO for the ACK
    set pins, 1 [1]
    in pins, 1 [1]                  ; sample DIO in the second half of CLK high
    set pins, 0 [1]
    push block
    jmp y-- byte
    set pindirs, 3 [1]              ; DIO low while CLK is low
    set pins, 1 [3]
    set pindirs, 1 [3]              ; STOP: DIO rises while CLK is high, held 4 us
.wrap
