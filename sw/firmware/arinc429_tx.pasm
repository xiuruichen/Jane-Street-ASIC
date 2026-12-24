; ARINC 429 transmitter: 32-bit word, BPRZ on a differential pair (Data A = P14, Data B = P15).
;
; Instructions : 25 (of 256)
; Engines/pins : 1 engine. P14 = Data A, P15 = Data B (SET group, 2 pins). Pair (A,B):
;                (1,0) = logic 1, (0,1) = logic 0, (0,0) = null.
; Protocol     : high speed 100 kbit/s. Bit = 10 us: null 5 us, then pulse 5 us. The word is
;                32 bits, wire bit 1 first, then a gap of 40 us (4 bit times) before the next.
; Host         : pushes one 32-bit word per message. Bits 0-30 are the 31 data bits in the
;                Rust arinc429 crate layout: bit i of the word is wire bit i+1, so the label is
;                bit-reversed in bits 0-7 (its MSB goes first), SDI bits 8-9, data bits 10-28
;                (LSB first), SSM bits 29-30. Bit 31 is ignored.
; Parity       : the engine sends wire bit 32 (odd parity over wire bits 1-31). The ISR is the
;                accumulator: each logic 1 toggles it (0 = even count so far, all ones = odd).
;                The parity bit is 1 when ISR is 0. CRC bank B is not used: its tap is at OUT LINE
;                (the line coder path), and this program drives the pins with SET.
; Timing       : tick = 1 us (baud=1000000, divider 60 at 60 MHz). Each bit is 5 ticks null, then
;                5 ticks pulse. Null begins with SET (pin low at its first tick) and the bit
;                count check sits inside the null, so no check tick falls in a pulse. After the
;                parity bit the gap is 40 ticks, so the word-to-word period is 32 x 10 + 40 = 360 us
;                (21600 clk).
; Oracle       : Python BPRZ decoder written from ARINC 429 (test_fw_arinc429.py), with the
;                published word E01F4050 (label 012, ground speed, data 2000, SSM 3) as anchor.
;                Spec: ARINC 429 bit timing and word layout. Primary text not read (paywalled);
;                the timing constants are the standard high-speed values as recalled (unverified).
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=2
    out_shift_right=1
    baud=1000000 fclk=FCLK
}
    set pindirs, 3
    pull block                      ; one word per message (manual pull, autopull off)
    set y, 31                       ; 31 data bits (wire bits 1-31 in the engine's count)
    mov isr, null                   ; parity accumulator = 0
bitstart:
    set pins, 0 [1]                 ; null: ticks 1-2
    jmp y-- nb                      ; tick 3: data bit while y != 0, else fall through to parity
    mov x, isr                      ; tick 4 (parity null)
    jmp !x p1                       ; tick 5: ISR == 0 (even count of ones) -> parity 1
p0:
    set pins, 2 [3]                 ; parity 0: A low, B high, 4 ticks
    jmp gapa                        ; 5th tick
p1:
    set pins, 1 [3]                 ; parity 1: A high, B low, 4 ticks
    jmp gapa                        ; 5th tick
nb:
    out x, 1                        ; tick 4: next data bit into X (LSB first)
    jmp !x pz                       ; tick 5: 0 -> negative pulse, else fall through to positive
pone:
    set pins, 1 [2]                 ; logic 1: A high, B low, ticks 1-3
    mov isr, ~isr                   ; tick 4: toggle parity accumulator
    jmp bitstart                    ; tick 5
pz:
    set pins, 2 [3]                 ; logic 0: A low, B high, ticks 1-4
    jmp bitstart                    ; tick 5
gapa:
    set pins, 0 [31]                ; 40 ticks of null in total (delay field max is 31)
    set pins, 0 [3]
    set y, 31
    mov isr, null
    pull block                      ; next word (waits here if the host has not pushed it)
    jmp bitstart
