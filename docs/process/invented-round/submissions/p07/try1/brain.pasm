; LARDER: judgement and reply digits. A digit d is handled as m = d+1, which is also what has to be pulled.
; Y = S. ISR collects the number, two bits a digit, so that packed numbers compare like the numbers.
; Host's word: bits 9..0 packed stock or free, 10 TELL, 11 DRAW, 12 nothing free
.config { push_thresh=10 pull_thresh=12 in_shift_right=true out_shift_right=true }

.macro red                      ; Y = Y mod 27
\@m:
    mov x, y
    sub x, 27
    and x, 0x8000
    jmp x-- \@d
    sub y, 27
    jmp \@m
\@d:
.endm
.macro next                     ; takes the next digit into X (as m) and S
    pull block
    mov x, y
    add y, x
    mov x, ~osr
    and x, 3
    add y, x
.endm

    mov isr, null
    set y, 7
    next
    red
    next
    red
nu:
    next
    in x, 2
    red
    jmp isrf nd
    jmp nu
nd:
    in y, 5
    in null, 17                 ; S above the number
    pull block
    pull block
    pull block                  ; check digits: always right
    pull block                  ; the host's word
    mov x, osr
    and x, 0x400
    jmp x-- tell
    mov y, osr
    and y, 0x3FF
    mov x, isr
    and x, 0x3FF
    sub x, y
    jmp !x eq
    and x, 0x8000
    jmp x-- gr
    mov x, osr                  ; number larger
    and x, 0x800
    jmp !x v3
    mov x, osr
    and x, 0x1000
    jmp x-- v3
    set x, 2
    jmp send
v3:
    set x, 3
    jmp send
eq:
    mov x, osr
    and x, 0x800
    jmp x-- v1
    set x, 2
    jmp send
gr:                             ; number smaller
    mov x, osr
    and x, 0x800
    jmp !x v1
    mov y, isr
    and y, 0x3FF
v1:
    set x, 1
send:                           ; X = verdict, Y = value
    mov osr, isr
    out null, 10
    mov isr, null
    in x, 2
    in y, 10
    in null, 20
    mov y, osr
    mov osr, isr
sl:
    out x, 2
    mov isr, x
    mov x, y
    add y, x
    mov x, isr
    push block
    add y, x
    red
    jmp osre cs
    jmp sl
cs:                             ; check = 26 - S, taken apart into digits
    set x, 26
    sub x, y
    mov y, x
c9:
    mov x, y
    and x, 0xFF
    sub x, 9
    and x, 0x8000
    jmp x-- c3
    add y, 16<<8
    sub y, 9
    jmp c9
c3:
    mov x, y
    and x, 0xFF
    sub x, 3
    and x, 0x8000
    jmp x-- c1
    add y, 4<<8
    sub y, 3
    jmp c3
c1:
    mov x, y
    and x, 0xFF
    mov osr, y
    out null, 8
    mov y, osr
    add y, x
    add y, 21                   ; every digit + 1
    mov osr, y
    set y, 2
cl:
    out x, 2
    mov isr, x
    push block
    jmp y-- cl
    jmp bye
tell:
    mov isr, null
    push block
bye:
    set x, 4
    mov isr, x
    push block
stop:
    jmp stop
