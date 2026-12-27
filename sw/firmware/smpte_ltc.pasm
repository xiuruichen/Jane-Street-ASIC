; SMPTE 12M linear time code (LTC) transmitter: 80-bit codewords in biphase mark.
;
; Instructions : 22 (of 256)
; Engines/pins : 1 engine. P14 = the biphase-mark signal as a logic level. The standard asks for a rise time
;                of 40 us +-10 us, so a real LTC output needs a filter and a line driver after the pin.
; Protocol     : bit 0 first. Every bit cell starts with an edge; a one has a second edge in its middle.
;                Bits 0-63 are time, flags and user bits; bits 64-79 are the fixed sync word.
; Host         : two words per codeword: bits 0-31, then bits 32-63, each least significant bit first.
;                The engine adds the sync word. The host sets every other bit: BCD time, the drop-frame and
;                colour-frame flags, the user bits and the polarity correction bit (bit 27 at 24 and 30
;                frames/s, bit 59 at 25). If the next codeword comes late, the last cell gets longer.
; Timing       : 50 ticks per cell. TICK_CLKS sets the frame rate, each one exactly:
;                30 -> 500, 30/1.001 (29.97) -> 500.5, 25 -> 600, 24 -> 625, 24/1.001 (23.98) -> 625.625.
; Sources      : SMPTE 12M-1-2008, read: section 9 and tables 2, 3 and 5.
; Oracle       : sw/tests/test_fw_smpte_ltc.py, a decoder in Python that sees only the pin.
.define PIN 14
.define TICK_CLKS 500

.config {
    out_base=PIN out_count=1 set_base=PIN set_count=1
    out_shift_right=1 pull_thresh=32
    div=TICK_CLKS
}
    set pins, 0
    set pindirs, 1
    mov isr, null                   ; ISR holds the line level
codeword:
    pull block                      ; bits 0-31
    set y, 63
bit:
    mov isr, ~isr
    mov pins, isr [19]              ; edge at the start of the cell
    pull ifempty block              ; bits 32-63
    out x, 1
    jmp !x zero
    mov isr, ~isr                   ; a one: second edge
    jmp half
zero:
    nop [1]
half:
    mov pins, isr [17]              ; 25 ticks after the edge
    jmp y-- next
    jmp osre sync                   ; OSR is empty after the data, not after the 16 bits of the sync word
    jmp codeword [1]
sync:
    set x, 0xBFFC                   ; bits 64-79 = 0011 1111 1111 1101, bit 64 first
    mov osr, x
    set y, 15
    jmp bit
next:
    jmp bit [4]
