; OSTLER, checking engine (E1). Fed by E0 only. ISR keeps the parameter word all the time:
; bits 4:0 port + 5, bits 31:16 floor + 370 + port.
; A pair (codes a, b) has 3a + b = digit + 5. Y sums weight * (digit + 5): bits 15:10 the check (0 when good),
; bits 9:0 port + 5 + amount + 365.
.config { out_base=2 out_count=1 set_base=2 set_count=1 out_shift_right=true in_shift_right=false }

.macro half w
    out x, 2
    jmp !x bad
    jmp \@next
\@add:
    add y, \w
\@next:
    jmp x-- \@add
.endm
.macro pair w
    pull block
    mov x, osr
    xor x, 5
    jmp !x bad                      ; a fence
    half (\w)
    half (\w)*3
.endm

    pull block
    mov isr, osr
    pull block
answer:
    irq clear 6
    set y, 9<<10
    pull block
    mov x, osr
    xor x, 5
    jmp !x fence
    jmp bad
fence:
    pair 1<<10
    mov x, y
    xor x, 18<<10                   ; digit 4: OFFER
    jmp !x offer
    jmp port
offer:
    irq set 6
port:
    pair (3<<10)+1
    mov x, isr
    sub x, y
    and x, 31
    jmp !x amount
    jmp bad
amount:
    pair (5<<10)+64
    pair (7<<10)+8
    pair (9<<10)+1
    pair 11<<10
    pair 13<<10
    pair 8<<10
    pair 1<<10
    mov x, y
    and x, 0xFC00
    jmp !x good
bad:
    pull block
    mov x, osr
    xor x, 16
    jmp !x ended
    jmp bad
ended:
    irq set 3
    jmp answer

good:
    wait 1 irq 6 timeout none
    mov x, y
    and x, 1023
    mov osr, isr
    out null, 16
    out y, 16
    sub x, y
    mov osr, x
    out null, 31
    out x, 1
    jmp !x take
    irq set 2
stop:
    jmp stop
take:
    irq set 1
    jmp stop
none:
    irq set 4
    jmp stop
