; NES / Famicom gamepad reader (latch, clock, serial data in).
;
; Instructions : 12 (of 256)
; Engines/pins : 1 engine. LATCH = P0 and CLK = P1 (SET group, push-pull), DATA = P8 (in_base).
; Protocol     : LATCH high for 12 us loads the pad's shift register (button A is then on DATA). CLK idles
;                high; each of 8 pulses is low for 6 us and high for 6 us, DATA is sampled at the end of
;                the low phase (the pad shifts on the rising edge). Order A, B, Select, Start, Up, Down,
;                Left, Right, a 0 on DATA meaning pressed.
; Host         : TX: any word triggers one read. RX: one word, bits 7:0 = DATA as sampled, A in bit 7
;                (an all-ones byte means nothing pressed or no pad).
; Timing       : tick = 1 us (div 60): LATCH 12 us, CLK low 6 us, CLK high 6 us (about 83 kHz clock).
; Oracle       : sigrok-cli spi (CPOL 1, CPHA 0, no chip select) stacked with nes_gamepad, and a
;                pad model in the test (self-model, written from the NES pad description).
; Spec         : NES controller protocol (community documentation; no vendor data sheet exists).
.config {
    set_base=0 set_count=2
    in_base=8
    in_shift_right=0
    div=60
}
    set pins, 2                     ; CLK high, LATCH low
    set pindirs, 3
.wrap_target
    pull block
    set pins, 3 [11]                ; LATCH high 12 us
    set pins, 2 [5]                 ; LATCH low, first bit valid
    mov isr, null
    set x, 7
bit:
    set pins, 0 [4]                 ; CLK low
    in pins, 1                      ; sample at the end of the 6 us low phase
    set pins, 2 [4]                 ; CLK high
    jmp x-- bit
    push block
.wrap
