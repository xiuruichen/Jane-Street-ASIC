; TALLYRUN, judging and answering engine (E1). LINE P0, pulled low by OE.
; Queue: runs from E0, then from the host: STATUS reply without tag (4 bytes), stock << 8, for first = 0..7 page[first..] in two words.
; Bytes come in at the top of ISR and stay there: for n = 2 it holds CHECK, second, first, HEAD at the end.
; Y = T << 24 | HEAD. OE register: 15..8 sum of the payload, 3..1 payload bytes to come. When sending: 6..3 bytes to send, Y = T << 24.
.config { in_base=0 out_base=0 out_count=16 set_base=0 set_count=1 push_thresh=8 pull_thresh=32 in_shift_right=true out_shift_right=true }
.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
.macro byte
\@l:
    pull block
    setr tmr, 34
    in osr, 2
    out null, 2
    out x, 1
    jmp x-- special
    jmp isrf \@d
    jmp \@l
\@d:
    mov x, isr
    mov isr, x
.endm
.macro top                      ; X += last byte << 24
    mov y, isr
    add x, y
    mov osr, isr
    out y, 24
    sub x, y
.endm
.macro neg to
    mov x, ::x
    and x, 1
    jmp x-- \to
.endm
.macro run                      ; rest of a run with the next digit, counted from setr tmr
    out x, 2
    in x, 2
    tw
\@a:
    jmp !x \@b
    sub x, 1
    jmp \@a [17]
\@b:
.endm
    mov pindirs, null
    mov pins, null
    mov isr, null
    set x, 14                   ; 3 * 90 mod 256
    in x, 8
    mov y, isr
    mov isr, null
    byte
    mov osr, isr
    out null, 24
    mov x, osr
    add x, y
    mov y, isr
    add x, y
    mov y, x
    out null, 2
    mov x, osr
    and x, 0xE
    mov pindirs, x
load:
    mov x, pindirs
    and x, 0xE
    jmp !x last
    byte
    mov osr, isr                ; sum and count
    out null, 16
    mov x, osr
    and x, 0xFF00
    mov osr, y
    mov y, x
    mov x, pindirs
    add x, y
    sub x, 2
    mov pindirs, x
    mov x, osr                  ; T = 3 * T + byte
    and x, 0xFF
    mov y, x
    mov x, osr
    sub x, y
    mov y, x
    mov x, osr
    add x, y
    add x, y
    top
    mov y, x
    jmp load
last:
    byte
    mov x, y
    top
    mov y, x                    ; (T + CHECK) << 24 | HEAD
    mov osr, x
    out null, 24
    mov x, osr
    sub x, 255
    jmp x-- badchk
    mov x, y
    and x, 0x3F
    sub x, 0x0D
    jmp !x over
    set x, 0
start:                          ; X: reply without CHECK, or 0: find it during the mark
    irq set 1
    tw
    set pindirs, 1
    setr tmr, 127
    mov osr, x
    jmp x-- go
    mov x, y
    and x, 0x3F
    sub x, 1
    jmp !x ask
    sub x, 0x11
    jmp !x draw
    sub x, 1
    jmp !x peek
    mov x, y
    and x, 7
    xor x, 4
    jmp !x label
    sub x, 1
    jmp !x r2
    and x, 4
    jmp x-- r2
    set x, 0x10E
    jmp tagged
badchk:
    set x, 0x10F
    jmp start
special:                        ; bit 3: cut short, else overlong: wait for the end
    out x, 1
    jmp x-- cut
drain:
    pull block
    out null, 3
    out x, 1
    jmp !x drain
    set x, 0x20F
    jmp broken
cut:
    set x, 0x30F
broken:
    setr tmr, 47
    jmp start
ask:
    pull block
    jmp tag
label:
    mov x, y
    and x, 0x38
    jmp !x r2
    mov x, pindirs
    and x, 0xFF00
    add x, 0x0C
    jmp tagged
draw:
    mov x, y
    and x, 0xFF
    mov y, x
    mov osr, isr
    out x, 24
    sub x, y                    ; amount << 8
    jmp !x r3
    mov isr, x
    pull block
    pull block
    mov x, osr
    add x, y
    mov y, isr
    sub x, y
    mov y, x                    ; the reply, with the HEAD of the request
    neg r4
    mov osr, y
    jmp go
r2:
    set x, 0x20E
    jmp tagged
r4:
    set x, 0x40E
    jmp tagged
r3p:
    mov y, isr
r3:
    set x, 0x30E
tagged:                         ; adds the tag of the HEAD in Y
    mov osr, x
tag:
    mov x, y
    and x, 0xC0
    mov y, x
    mov x, osr
    add x, y
    mov osr, x
    jmp go
peek:
    mov osr, isr
    out null, 8
    out x, 8
    out y, 8
    jmp !y r3p
    mov osr, x
    mov x, y
    and x, 0xF8
    jmp x-- r3p
    mov x, osr
    add x, y
    sub x, 9
    mov x, ::x
    and x, 1
    jmp !x r3p
    mov osr, isr
    mov isr, null
    set x, 3
    in x, 3
    out null, 6
    out y, 2
    out x, 8
    in osr, 3
    in y, 2
    pull block
    pull block
skip:
    jmp !x there
    pull block
    pull block
    sub x, 1
    jmp skip
there:
    mov osr, isr
    out null, 24
go:                             ; bytes in OSR, HEAD lowest; more in the queue
    mov isr, null
    set x, 165
    in x, 8
    mov y, isr
    mov x, osr
    and x, 0x38
    add x, 0x11
    mov pindirs, x
    tw
    set pindirs, 0
    setr tmr, 26
send:
    pull ifempty block
    mov isr, null
pair:
    run
    set pindirs, 1
    setr tmr, 26
    run
    set pindirs, 0
    setr tmr, 26
    jmp isrf sent
    jmp pair
sent:
    mov x, y                    ; T
    add x, y
    add x, y
    mov y, isr
    add x, y
    mov y, x
    mov x, pindirs
    sub x, 8
    mov pindirs, x
    jmp !x over
    sub x, 8
    jmp x-- send
    mov osr, ~y
    out null, 24
    jmp send
over:
    irq set 0
stop:
    jmp stop
