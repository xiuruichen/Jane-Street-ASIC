; IRIG-B DC level-shift (DCLS) time code transmitter, 100 pps, format B000 frame.
;
; Instructions : 32 (of 256)
; Engines/pins : 1 engine. Output on P14 (SET group, 1 pin). Idle low.
; Protocol     : frame = 100 index counts of 10 ms (1 s). Binary 0 = high 2 ms, low 8 ms;
;                binary 1 = high 5 ms, low 5 ms; position identifier (Pr, P1..P9) = high 8 ms,
;                low 2 ms. Position identifiers sit at index 0, 9, 19, 29, 39, 49, 59, 69, 79,
;                89; the other 90 index counts are data bits.
; Host         : pushes only the 90 data bits of each frame, in index order (1-8, 10-18,
;                20-28, ..., 80-88, 90-99), MSB first, 32 per word. The program creates every
;                width, every position identifier and the frame timing.
; Timing       : tick = 0.25 ms (baud=4000, divider 15000 at 60 MHz). Symbol = 40 ticks.
;                Frame = 4000 ticks = 1 s. Frame state (which identifier is next) is kept in
;                ISR between symbols; X holds each data bit.
; Oracle       : Python decoder written from IRIG Standard 200-04 (test_fw_irigb.py): symbol
;                widths and position identifier spacing (sections 3.2.4, 3.2.5, 3.2.8), BCD
;                digit positions (Table 3-3, Table 6-5). Year bits (Table 6-6) are not tested:
;                the text extraction of that table is garbled for the tens weights.
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    autopull=1 pull_thresh=32 out_shift_right=0
    baud=4000 fclk=FCLK
}
    set pindirs, 1
    set y, 0                        ; no data symbols pending at start
    mov isr, null                   ; frame state 0: next identifier is Pr (frame start)
top:
    jmp y-- dfetch                  ; more data symbols in this group? else position identifier
    mov x, isr                      ; frame state
    jmp x-- nz                      ; state 0: frame start (Pr at index 0)
; state 0 -> Pr: group of 8 data symbols follows (indices 1-8)
    set pins, 1 [29]                ; 30 ticks high
    set x, 17                       ; next state (identifier P1 at index 9)
    set y, 8
    set pins, 0 [2]
    mov isr, x
    jmp top
nz:
    set pins, 1 [28]                ; identifier high, 29 ticks
    jmp x-- l2                      ; state >= 2: a 9-symbol group follows
; state 1 -> P9 at index 89 (last identifier): group of 10 data symbols (90-99)
    set x, 0
    set y, 10
    set pins, 0 [2]
    mov isr, x
    jmp top
l2:
; identifiers P1..P8: a group of 9 data symbols follows each
    set y, 9
    nop
    set pins, 0 [2]
    mov isr, x
    jmp top
dfetch:
    out x, 1                        ; data bit (MSB first)
    jmp !x dz
    set pins, 1 [19]                ; binary 1: 20 ticks high (5 ms)
    set pins, 0 [15]                ; 16 ticks low, then the next symbol
    jmp top
dz:
    set pins, 1 [7]                 ; binary 0: 8 ticks high (2 ms)
    set pins, 0 [27]                ; 28 ticks low (8 ms with the jump)
    jmp top
