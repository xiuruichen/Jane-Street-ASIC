; SMPTE 12M LTC transmitter (biphase mark) on P14, one 80-bit codeword per 80 bit cells.
;
; Instructions : 48 (of 256)
; Engines/pins : 1 engine. Output PIN = P14 (SET PINS). Idle level before the first cell is low.
; Protocol     : SMPTE 12M-1-2008 section 9. Codeword = 80 bits, bit 0 transmitted first (section 9.1).
;                Biphase mark (section 9.3): a transition at every bit-cell boundary; a logical 1 has
;                an extra transition at the cell midpoint; a logical 0 has none.
;                Bit rate 2400 bit/s at 30 fps: Fe = 80 x Ff (section 9.4).
; Host         : one config word first (value 79, loaded to ISR). Then 5 TX words per codeword. Word w
;                carries codeword bits 16w..16w+15 in its LOW 16 bits, bit 16w+j at bit j (LSB first).
;                The high 16 bits of each word are discarded. The host supplies every bit: the time
;                address, flags, binary groups, the polarity correction bit (section 9.2.3) and the
;                sync word (Table 5). The engine does the modulation and the bit timing only.
; Timing       : one tick = FCLK/120000 clk (500 clk at 60 MHz, tick rate 120 kHz). A bit cell is 50 ticks
;                = 25000 clk = 1/2400 s; each cell is two halves of 25 ticks, each half exact.
;                The codeword boundary is handled by a copy of the cell with one tick more (the reload
;                of Y) and one tick less in the first-half delay, so every cell is 50 ticks.
; Oracle       : sw/tests/test_fw_smpte_ltc.py (independent decoder). It reads the pin edges, finds the
;                cell grid, decodes biphase mark from the midpoint transitions and checks the sync word,
;                the polarity rule and the Table 2-4 fields against literal tables from the standard.
; Spec         : SMPTE 12M-1-2008 sections 9.1-9.4, Tables 2-5. Text read from the public PDF.
;
; Count: Y = 79 at the start of each codeword; the second half of each bit does jmp y--, so the
; fall-through happens on the 80th bit (Y = 0). Labels: F = first half (set pins, out x,1, jmp !x),
; B = second half for a 1 (level inverted, state kept), Z = second half for a 0 (level kept,
; state inverted), FB = codeword-boundary first half (mov y,isr added, delay one tick less).
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    out_shift_right=1
    autopull=1 pull_thresh=16
    div=FCLK/120000
}
    set pindirs, 1
    pull block                  ; config word = 79
    mov isr, osr
    out null, 32                ; consume config; autopull fetches codeword word 0
FBH0:                           ; start in state H (first half high), boundary entry
    set pins, 1 [21]
    mov y, isr
    out x, 1
    jmp !x ZH
BH0:                            ; second half of a 1, state H (level low)
    set pins, 0 [23]
    jmp y-- FH
FH:                             ; first half, state H (level high)
    set pins, 1 [22]
    out x, 1
    jmp !x ZH
BH1:                            ; second half of a 1, state H, then boundary copy
    set pins, 0 [23]
    jmp y-- FH
FBH1:                           ; boundary first half, state H (after BH1)
    set pins, 1 [21]
    mov y, isr
    out x, 1
    jmp !x ZH
BH2:
    set pins, 0 [23]
    jmp y-- FH
ZH:                             ; second half of a 0, state H (level high), next state L
    set pins, 1 [23]
    jmp y-- FL
FBL0:                           ; boundary first half, state L (after ZH)
    set pins, 0 [21]
    mov y, isr
    out x, 1
    jmp !x ZL
BL0:
    set pins, 1 [23]
    jmp y-- FL
FL:                             ; first half, state L (level low)
    set pins, 0 [22]
    out x, 1
    jmp !x ZL
BL1:                            ; second half of a 1, state L, then boundary copy
    set pins, 1 [23]
    jmp y-- FL
FBL1:                           ; boundary first half, state L (after BL1)
    set pins, 0 [21]
    mov y, isr
    out x, 1
    jmp !x ZL
BL2:
    set pins, 1 [23]
    jmp y-- FL
ZL:                             ; second half of a 0, state L (level low), next state H
    set pins, 0 [23]
    jmp y-- FH
FBH2:                           ; boundary first half, state H (after ZL)
    set pins, 1 [21]
    mov y, isr
    out x, 1
    jmp !x ZH
BH3:
    set pins, 0 [23]
    jmp y-- FH
