; APA102 / SK9822 LED strip driver over a two-wire SPI-like link (SCK + MOSI).
;
; Instructions : 34 (of 256)
; Engines/pins : 1 engine. SCK = P0 (side-set), MOSI = P1 (OUT PINS).
; Protocol     : start frame 32 zero bits; per LED 111 + 5-bit brightness + B + G + R;
;                end frame of 64 one bits (>= n/2 clocks for n LEDs, n up to 128).
; Host         : word 0 = LED count (1..128); then one word per LED:
;                brightness << 24 | blue << 16 | green << 8 | red (brightness 5 bits).
;                The firmware adds the three leading ones.
; Timing       : SCK = 5 MHz (tick = 100 ns, 6 clks, two ticks per bit); mode 0 (SCK idles
;                low, data changes while it is low).
; Oracle       : sigrok-cli spi (byte stream vs the APA102 frame layout) + a bit-level
;                reference; rgb_led_spi decodes WS2801, not APA102. Spec: APA102 datasheet.
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=1 set_count=1
    out_shift_right=0
    div=6
}
.macro bits n                       ; send n bits from OSR, MSB first
    set x, \n - 1 side 0
\@b:
    out pins, 1 side 0
    jmp x-- \@b side 1
.endm
    mov pindirs, ~null side 0
    mov pins, null side 0
.wrap_target
    pull block side 0
    mov y, osr
    sub y, 1
    mov isr, y                      ; ISR = LED count - 1
    mov osr, null
    bits 32                         ; start frame
led:
    pull block side 0
    mov y, osr
    mov osr, ~null
    bits 3                          ; 111
    mov osr, y
    out null, 3                     ; drop the unused top 3 bits
    bits 29
    mov y, isr
    jmp y-- more side 0
    jmp end side 0
more:
    mov isr, y
    jmp led side 0
end:
    mov osr, ~null
    bits 32
    mov osr, ~null
    bits 32                         ; end frame
.wrap
