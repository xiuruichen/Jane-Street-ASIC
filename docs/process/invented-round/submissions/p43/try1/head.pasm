; DOSELANE head, wire engine (E0): receives, checks, times ERR, clocks replies out. One pass per exchange, the host restarts it.
; P0 L0, P1 L1, P2 CK, side: P13 RDY, P14 ERR. OE bits P6-P11 (unused pins) are scratch: [7:6] ~S_old, [11:8] low nibble.
; Check state word: P<<24 | Q<<16 | rest<<8 | i
; Queue: six parameter words from the host (forwarded to E1 when the check is right), then the reply bytes of E1, each twice.
.side_set 2
.define RDY 1
.define ERR 2
.define CK 2
.define TCUT 367
.config { in_base=0 out_base=0 out_count=12 set_base=0 set_count=2 side_base=13
          in_shift_right=false out_shift_right=false push_thresh=8 pull_thresh=8 }

.macro body                     ; one symbol after the CK rise; X = ~S_old
    mov y, pins
    add x, y
    in x, 2
    mov x, ~y
    wait 0 pin CK
    setr tmr, TCUT
.endm
.macro recv                     ; the 4 symbols of a byte into ISR
\@s:
    wait 1 pin CK timeout cut
    body
    jmp isrf \@d
    jmp \@s
\@d:
.endm
.macro savex                    ; ~S_old and the low nibble of the byte to scratch; Y = byte, ISR = byte
    mov y, isr
    in x, 2
    in null, 6
    mov pindirs, isr
    mov isr, y
.endm
.macro restore                  ; ISR = state -> OSR = state, ISR empty, X[1:0] = ~S_old
    mov osr, pindirs
    out null, 24
    out x, 2
    mov osr, isr
    mov isr, null
.endm
.macro send                     ; 4 symbols from the top of OSR, X = S_old
\@s:
    out y, 2
    add x, y
    add x, 1
    wait 1 pin CK
    mov pins, x
    wait 0 pin CK
    jmp osre \@d
    jmp \@s
\@d:
.endm
.macro check                    ; Y = byte, OSR = state -> ISR = P,Q (16 bits), X = rest<<8 | i
    out x, 8
    add x, y
    in x, 8
    in x, 8
    mov y, osr
    mov osr, isr
    out null, 19
    out x, 8
    mov osr, y
    out y, 8
    xor y, x
    mov isr, x
    out x, 16
    add y, x
    in y, 8
.endm

    mov pindirs, null
    set x, 0xC35A               ; P=C3 Q=5A, 
    mov isr, x
    set x, 0x201                ; rest = 2 until byte 1 gives the load count, i = 1
    in x, 16
    mov osr, isr
    mov isr, null
    set x, 0                    ; ~3
    wait 1 pin CK side RDY      ; no time limit for the first pulse; RDY falls right after it
    jmp first
next:
    mov y, x
    and y, 0xF00
    restore
    jmp !y pbyte
rsymb:
    wait 1 pin CK timeout cut
first:
    body
    jmp isrf byte
    jmp rsymb
byte:
    savex
    push block
    check
    set y, 0x102
    jmp x!=y normal
    mov x, pindirs              ; byte 1: rest = low nibble
    and x, 0xF00
    or x, 3
    jmp store
normal:
    sub x, 255                  ; rest - 1, i + 1
store:
    in x, 16
    jmp next

cut:
    irq set 1
err:
    nop side ERR [31]
    nop side ERR [31]
    nop side ERR [31]
    nop side ERR [23]
done:
    irq set 0
stop:
    jmp stop

badp:
    restore
    recv
bad:
    irq set 2
    setr tmr, 125
badw:
    jmp tmr_z err
    jmp badw

pbyte:
    recv
    savex
    push block
    out x, 8
    jmp x!=y badp
    mov y, osr                  ; Q rest i 0
    or y, x
    mov isr, y
    restore
    recv
    mov y, isr
    push block
    out x, 8
    jmp x!=y bad
    setr tmr, 120
    out null, 16
    out y, 8                    ; P
    mov isr, y
    in x, 8
    set y, 1
    in y, 16
    mov y, isr                  ; Y = state for the reply, i = 1
    set x, 5
fwd:
    pull block
    mov isr, osr
    push block
    jmp x-- fwd
    mov isr, y
    pull block                  ; first reply byte, 0: no reply
    mov x, osr
    jmp !x done
claimw:
    jmp tmr_z claim
    jmp claimw
claim:
    mov pins, null
    set pindirs, 3
rbyte:                          ; OSR = byte, ISR = state
    mov y, osr
    mov osr, isr
    check
    add x, 1
    in x, 16
    pull block                  ; the byte again at the top, below it 1 if it is the last
    mov x, pins                 ; S_old
    send
    out y, 8
    jmp y-- rcheck
    pull block
    jmp rbyte
rcheck:
    mov osr, isr
    send
    mov osr, osr
    send
    nop [18]
    set pindirs, 0
    jmp done
