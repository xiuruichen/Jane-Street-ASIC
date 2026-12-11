; SENT (SAE J2716) single-edge nibble transmission, one fast-channel frame per host word.
;
; Instructions : 24 (of 256)
; Engines/pins : 1 engine. SENT signal = PIN (default P14, side-set, idle high). P15 is a sink
;                for the TX line coder so the CRC tap sees the data nibbles (no pin function).
; Protocol     : sync pulse of 56 ticks, then 8 nibble pulses: status, six data nibbles,
;                CRC. A pulse is 5 ticks low then high; its length from falling edge to
;                falling edge is 12 + nibble value ticks. A pause pulse (about 48 ticks,
;                within the 12 to 768 allowed) follows the CRC; the next frame's setup runs
;                inside it. If the host FIFO is empty the pause stretches.
; CRC          : bank A, host-loaded: width 4, poly 0xD (x^4 + x^3 + x^2 + 1), init 0x5, no
;                reflection, xorout 0, fed the six data nibbles (the status nibble is not
;                covered), nibble MSB first. This is the "legacy" J2716 CRC without the extra
;                final zero nibble of the recommended implementation.
; Host         : one TX word per frame = status << 24 | d1 << 20 | ... | d6 (28 bits,
;                right-aligned), status first, then d1 to d6, then the CRC.
; Timing       : tick = TICK clks (default 180 = 3 us at 60 MHz).
; Oracle       : self-oracle in the test (falling-edge interval decoder and a bit-serial
;                CRC-4); sigrok has no SENT decoder and the CRC convention above is taken
;                from the spec text, not checked against a third-party implementation.
.define PIN 14
.define TICK 180
.side_set 1
.config {
    side_base=PIN
    out_base=15 out_count=1
    out_shift_right=0 in_shift_right=0
    div=TICK
    crc_a=CRC1_PARITY
}
.macro pulse                        ; one nibble pulse: x = nibble value from OSR
    out x, 4 side 0
    nop side 0 [3]
    nop side 1 [4]
\@h:
    jmp x-- \@h side 1
.endm
    set pindirs, 1 side 1
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block side 1
    mov y, osr side 1               ; y = frame word (right-aligned, 28 bits)
    out null, 8 side 1              ; drop the status nibble: data nibbles at the top
    crc reset side 1
    crc enable side 1
    out line, 24 side 1             ; CRC taps the six data nibbles, MSB first
    crc disable side 1
    mov isr, null side 1
    in y, 28 side 1
    in crc, 4 side 1                ; ISR = status, six data nibbles, CRC
    mov osr, isr side 1
    set y, 7 side 1
    nop side 0 [4]                  ; sync: 5 low, 51 high
    nop side 1 [31]
    nop side 1 [18]
nib:
    pulse
    jmp y-- nib side 1
    nop side 0 [4]                  ; pause pulse: 5 low, then high until the next sync
    nop side 1 [31]                 ; (37 ticks + the 11 ticks of setup at the top)
.wrap
