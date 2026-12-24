; ARINC 429 transmitter: 32-bit word, BPRZ on a differential pair (Data A = P14, Data B = P15).
;
; Instructions : 19 (of 256)
; Engines/pins : 1 engine. P14 = Data A, P15 = Data B (SET group, 2 pins). Pair (A,B):
;                (1,0) = logic 1, (0,1) = logic 0, (0,0) = null.
; Protocol     : high speed 100 kbit/s. Bit = 10 us: 5 us pulse then 5 us null. The word is
;                32 bits, wire bit 1 first, then a gap of 4 bit times (40 us) before the next.
; Host         : pushes one 32-bit word per message in the register layout used by the
;                Rust arinc429 crate: bit i of the word is wire bit i+1, so the label is
;                bit-reversed in bits 0-7 (its MSB goes first), SDI bits 8-9, data bits 10-28
;                (LSB first), SSM bits 29-30, odd parity bit 31. The program shifts LSB first.
;                The host computes the parity bit (this program does not compute parity).
;                Known deviation: the engine does not yet generate parity (see handback).
; Timing       : tick = 1 us (baud=1000000, divider 60 at 60 MHz). Pulse = 5 ticks, null = 5
;                ticks per bit. After the last bit the gap is 40 ticks, so word-to-word
;                period = 32 x 10 + 40 = 360 us (21600 clk).
; Oracle       : Python BPRZ decoder written from ARINC 429 (test_fw_arinc429.py), with the
;                published word E01F4050 (label 012, ground speed, data 2000, SSM 3) as anchor.
;                Spec: ARINC 429 bit timing and word layout. Primary text not read (paywalled);
;                the timing constants are the standard high-speed values as recalled (unverified).
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=2
    out_shift_right=1
    autopull=1 pull_thresh=32
    baud=1000000 fclk=FCLK
}
    set pindirs, 3
    set y, 31                       ; 32 bits per word
null:
    set pins, 0 [2]                 ; null, tick 1-3
    out x, 1                        ; next wire bit into X
    jmp !x pzero                    ; 0 -> negative pulse, else fall through to positive
pone:
    set pins, 1 [3]                 ; logic 1: A high, B low, 4 ticks
    jmp y-- null                    ; 5th tick; more bits -> null
gapa:
    set pins, 0 [31]                ; end of word: 34 ticks of null (delay field max is 31)
    set pins, 0 [1]
    set pins, 0 [3]
    set y, 31
    jmp null
pzero:
    set pins, 2 [3]                 ; logic 0: A low, B high, 4 ticks
    jmp y-- null
gapb:
    set pins, 0 [31]
    set pins, 0 [1]
    set pins, 0 [3]
    set y, 31
    jmp null
