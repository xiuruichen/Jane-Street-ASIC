; PT2262 / SC5262 tri-state remote-control encoder (433 MHz / 315 MHz key-fob remotes), pulse-width coded.
;
; Instructions : 37 (of 256)
; Engines/pins : 1 engine. Output PIN = P14 (SET PINS), idle low. A high level is "carrier on".
; Protocol     : a code word is 12 trits (address A0..A11, the last four are also data pins). A trit is four pulses, high
;                then low, twice: "0" = short, long, short, long; "1" = long, short, long, short; "float" (f) = short,
;                long, long, short. A short pulse is one unit alpha, a long pulse three. The word ends with a sync: one
;                short high and 31 units low. The remote repeats the word several times while a key is pressed.
; Host         : one TX word per code word: trit i in bits [2i+1:2i], 0 = "0", 1 = "1", 2 = "f". Send the word again for each
;                repeat.
; Method       : one alpha is 8 ticks (tick = 43.75 us, div 2625 at 60 MHz, alpha = 350 us). The bookkeeping between trits (5 ticks) is
;                taken out of the last low pulse of the previous trit, so every pulse is exact in ticks.
; Timing       : alpha 350 us (a real PT2262 runs between 150 us and 600 us by its oscillator resistor); a word is
;                about 45 ms.
; Oracle       : sigrok-cli rc_encode decodes each trit as 0, 1 or f (a pulse-ratio decoder); widths asserted on the trace.
;                Spec: PT2262 data sheet.
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=1
    out_shift_right=1
    div=FCLK / 1000 * 350 / 8000
}
    set pindirs, 1
    set pins, 0
.wrap_target
    pull block
    set y, 11                       ; 12 trits
trit:
    out x, 2
    jmp !x t0
    sub x, 1
    jmp !x t1
    set pins, 1 [7]                 ; "f": short, long, long, short
    set pins, 0 [23]
    set pins, 1 [23]
    set pins, 0 [2]
    jmp y-- trit
    jmp sync
t1:
    set pins, 1 [23]                ; "1": long, short, long, short
    set pins, 0 [7]
    set pins, 1 [23]
    set pins, 0 [2]
    jmp y-- trit
    jmp sync
t0:
    nop [1]                         ; the same 4 ticks as the other two paths
    set pins, 1 [7]                 ; "0": short, long, short, long
    set pins, 0 [23]
    set pins, 1 [7]
    set pins, 0 [18]
    jmp y-- trit
    jmp sync
sync:
    nop [2]
    set pins, 1 [7]                 ; sync: one short high, then 31 units low
    set pins, 0 [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [17]
.wrap
