; ARINC 429 transmitter, high speed (100 kbit/s): sends 32-bit words with odd parity.
;
; Instructions : 25 (of 256)
; Engines/pins : 1 engine. P14 = line A, P15 = line B, logic levels for an ARINC 429 line driver.
;                (A,B) = (1,0) is a one, (0,1) a zero, (0,0) null.
; Protocol     : 10 us per bit: pulse 5 us, then null 5 us. 32 bits per word, bit 1 first. After bit 32 the
;                line stays null for at least 4 more bit times (40 us) before the next word.
; Host         : one 32-bit word per ARINC word: bit k of the host word is ARINC bit k + 1.
;                Label = ARINC bits 1 to 8, most significant bit first, so the host reverses it. SDI = bits
;                9 and 10, data = 11 to 29, SSM = 30 and 31. Bit 31 of the host word is ignored:
;                the engine sends the odd parity bit there. Low speed (12.5 kbit/s) is not included.
; Timing       : tick = 1 us (60 clk). In the code each step is the null that ends the bit before (5 ticks),
;                then the pulse (5 ticks). Words that are already queued start every 360 us.
; Sources      : ARINC 429 itself was not read (it is sold). Secondary source, read: AIM, ARINC 429
;                Programmer's Guide v9.8.0, sections 1.2 and 1.3: rate, pulse in the first half of the bit,
;                4 bit times between words, odd parity, label MSB first. Example word E01F4050 (label 012,
;                data 2000): documentation of the Rust crate arinc429.
; Oracle       : sw/tests/test_fw_arinc429.py, a decoder in Python that requires every edge to be exact.
.define PIN 14
.define FCLK 60000000

.config {
    set_base=PIN set_count=2
    out_shift_right=1
    baud=1000000 fclk=FCLK
}
    set pindirs, 3
    pull block                      ; ARINC bits 1 to 31 in host bits 0 to 30
    set y, 31                       ; 31 bits, then parity
    mov isr, null                   ; parity: 0 = even number of ones so far
bitstart:
    set pins, 0 [1]                 ; null: ticks 1 and 2
    jmp y-- nb                      ; tick 3: next bit; after 31 bits go on to parity
    mov x, isr                      ; tick 4
    jmp !x p1                       ; tick 5: even so far: the parity bit is a one
p0:
    set pins, 2 [3]                 ; zero
    jmp gapa
p1:
    set pins, 1 [3]                 ; one
    jmp gapa
nb:
    out x, 1                        ; tick 4
    jmp !x pz                       ; tick 5
pone:
    set pins, 1 [2]                 ; one: pulse on A, 5 ticks
    mov isr, ~isr                   ; one more one
    jmp bitstart
pz:
    set pins, 2 [3]                 ; zero: pulse on B, 5 ticks
    jmp bitstart
gapa:
    set pins, 0 [31]                ; 40 ticks of null up to bitstart, which adds 5
    set pins, 0 [3]
    set y, 31
    mov isr, null
    pull block                      ; next word; the line stays null until there is one
    jmp bitstart
