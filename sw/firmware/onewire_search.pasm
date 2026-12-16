; Instructions : 125 (of 256)
; Engines/pins : 1 engine. DQ = P0 (open drain).
; Timing       : standard speed; reset low 490 us, read slot low 6 us, sample 11 us after the falling edge, 70 us slots.
; Oracle       : Python 1-Wire network with several devices on a wired-AND line (own SEARCH ROM state machine), sigrok-cli onewire_network (test_fw_onewire_search.py).
; Spec         : Maxim 1-Wire standard speed, Maxim application note 187 (1-Wire search algorithm)
;
; 1-Wire ROM search pass (master), standard speed. One command runs one SEARCH ROM
; (0xF0) or ALARM SEARCH (0xEC) pass over all 64 ROM bit positions: reset and presence,
; the command byte, then per position a read slot (the bit), a read slot (its complement)
; and a write slot (the direction). The host owns the walk of the binary tree (AN187),
; the firmware does all the slot timing and the per-position decision.
;
; TX words : command byte (0xF0 or 0xEC), path low 32 bits, path high 32 bits.
;            Path bit i (i = 0 is the first ROM bit on the wire) is the direction taken at
;            position i when the devices disagree in a way that needs a choice (a bit
;            and its complement both read 0, a discrepancy).
; RX words : 4 words of 2 bits per position, first the bit then its complement, position 0
;            in bits [1:0] of word 0, position 16 in bits [1:0] of word 1, and so on; then
;            a status word. 0 = the pass ran to the end, 1 = no presence pulse, 2 = a
;            position read 1 and 1 (no device takes part); the position words after that
;            point are 0 and the bus is left idle. The words are always 5, so the host reads
;            a fixed block. The direction taken is the bit when bit and complement differ
;            and the path bit when both are 0.
.define PIN 0

.config {
    set_base=PIN set_count=1
    in_base=PIN jmp_pin=PIN
    div=60
    out_shift_right=1 in_shift_right=1
    push_thresh=32 pull_thresh=32
}

; wait n us (n >= 4): TMR loaded with n-4, the loop adds ~3-4 ticks
.macro delay_us n
    setr tmr, \n - 4
\@lp:
    jmp tmr_z \@done
    jmp \@lp
\@done:
.endm

; read slot: pull low 6 us, release, sample the line 11 us after the falling edge into ISR
.macro read_slot
    set pindirs, 1
    delay_us 6
    set pindirs, 0
    delay_us 4
    in pins, 1
.endm

.macro write0
    set pindirs, 1
    delay_us 61
    set pindirs, 0
    delay_us 9
.endm

.macro write1
    set pindirs, 1
    delay_us 6
    set pindirs, 0
    delay_us 62
.endm

    set pins, 0                     ; pin value 0: drive means "pull low"
    set pindirs, 0                  ; released
cmd:
    pull block                      ; command byte
    set pindirs, 1                  ; reset: pull low
    delay_us 490
    set pindirs, 0
    delay_us 68
    jmp pin nopres                  ; line high at the presence sample: nobody there
    delay_us 400                    ; finish the 960 us reset slot
    set x, 7
cbit:
    out y, 1                        ; command byte, LSB first
    jmp !y cbit0
    write1
    jmp cnext
cbit0:
    write0
cnext:
    jmp x-- cbit
    pull block                      ; path low word
    set x, 63                       ; 64 positions
pos:
    pull ifempty block              ; path high word after 32 positions
    out y, 1                        ; path bit of this position
    read_slot
    jmp pin id1
    delay_us 54                     ; id = 0, rest of the 70 us slot
    read_slot
    jmp pin id0cmp1
    delay_us 54                     ; 0 and 0: a discrepancy, the path decides
    jmp !y dir0
    jmp dir1
id0cmp1:
    delay_us 54
    jmp dir0                        ; 0 and 1: every device here has a 0
id1:
    delay_us 54
    read_slot
    jmp pin nodev                   ; 1 and 1: nobody takes part
    delay_us 54
    jmp dir1                        ; 1 and 0: every device here has a 1
dir0:
    write0
    jmp next
dir1:
    write1
next:
    push iffull block
    jmp x-- pos
    set y, 0
fin:
    mov isr, y                      ; status word after the four position words
    push block
    jmp cmd

nopres:
    set y, 1
    pull block                      ; keep the TX ring aligned: consume the path words
    set x, 63
    jmp pad
nodev:
    set y, 2
    jmp pad_push
pad_push:
    push iffull block               ; finish this position, then zero fill the rest
    jmp x-- pad
    jmp fin
pad:
    pull ifempty block
    out null, 1
    in null, 2
    jmp pad_push
