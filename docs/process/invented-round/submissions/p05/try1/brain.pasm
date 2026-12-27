; Selvedge head, judging engine (E1): decides whether there is a reply (flag 5) and which one (flags 0-2).
; Queue: Y at the start, the two bounds of the target, then the words of E0.
; Y: bits 4:0 and 9:5 slant sum, still to be folded (row r is added shifted by r; bits 9:5 start with the own head),
;    24:10 the three rows of a target with their edge bits already as in the reply, 25 guard, 30:26 slant constant.
; Only a request to the own head can get a reply, so everything else ends in "stop".
.config { in_shift_right=false out_shift_right=true pull_thresh=32 }

.macro data p                           ; next word: a row with parity p/2; cells then in OSR[24:20]
    pull block
    out x, 2
    sub x, \p
    jmp !x \@ok
    jmp stop
\@ok:
.endm
.macro sum r                            ; row r into the slant sum
    out null, 20-\r
    mov x, osr
    xor y, x
.endm
.macro target r
    mov x, osr
    xor y, x
    out null, 30-6*\r
    mov x, osr
    xor y, x
.endm
.macro free r, p                        ; row r of an unknown kind: it may be the slant row
    pull block
    out x, 2
    sub x, 1
    jmp !x freeend
    add x, 1
    sub x, \p
    jmp !x \@par
    irq set 3
\@par:
    out null, 20-\r
    mov x, osr
    xor y, x
    mov isr, y
    xor y, x
    out null, \r
    mov x, osr
    xor y, x
    mov osr, y
    out x, 5
    out y, 5
    irq clear 4
    jmp x!=y \@no
    irq set 4
\@no:
    mov y, isr
    wait 1 irq 3 timeout \@go
    jmp freelast
\@go:
.endm

    pull block
    mov y, osr
    pull block
    mov isr, osr
    data 2
    sum 0
    mov osr, y
    out x, 5
    jmp !x own
stop:
    jmp stop
own:
    data 0
    sum 1
    sub x, 12
    jmp !x gauge
    sub x, 8
    jmp !x aim
    sub x, 20
    jmp !x halt

    irq set 1                           ; unknown: 6
    irq set 2
    free 2, 2
    free 3, 0
    free 4, 2
    jmp slant
freelast:
    pull block
    out x, 2
    sub x, 1
    jmp !x freeend
    jmp stop
freeend:
    wait 1 irq 4 timeout stop
    irq set 5
    jmp stop

halt:                                   ; 5
    irq set 0
    irq set 2
    jmp slant

gauge:                                  ; 0, 1, refused 2
    data 2
    sum 2
    sub x, 4
    jmp !x slant
    sub x, 4
    jmp !x peak
    irq set 1
    jmp slant
peak:
    irq set 0
slant:
    pull block
    out x, 1
    jmp !x slant2
    jmp stop
slant2:
    out null, 21
    mov x, osr
    xor y, x
    mov osr, y
    out x, 5
    out y, 5
    jmp x!=y stop
end:
    pull block
    out x, 2
    sub x, 1
    jmp !x reply
    jmp stop
reply:
    irq set 5
    jmp stop

aim:                                    ; too small 3, too large 4, done 7
    data 2
    target 2
    and x, 64
    mov osr, isr
    jmp !x small
    irq set 2
    out null, 15
    jmp bound
small:
    irq set 0
    irq set 1
bound:
    out x, 15
    mov isr, x
    in null, 10
    data 0
    out null, 5
    target 3
    data 2
    out null, 10
    target 4
    mov x, isr
    sub y, x
    mov osr, y
    add y, x
    out null, 25
    out x, 1
    jmp !x below
    irq set 2
    jmp seal
below:
    irq set 0
    irq set 1
seal:
    pull block
    out x, 1
    jmp !x seal2
    jmp stop
seal2:
    out null, 21
    mov isr, osr
    mov x, osr
    xor y, x
    mov osr, y
    out x, 5
    out y, 5
    jmp x!=y stop
    out y, 15
    out null, 1
    out x, 5
    mov osr, isr
    in y, 15
    mov y, osr
    xor x, y
    in x, 4
    mov osr, x
    out null, 4
    in osr, 1
    in null, 12
    push block
    jmp end
