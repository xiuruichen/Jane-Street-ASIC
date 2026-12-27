; RONDEL listener: every interval of RIM becomes a letter of two bits (0 A, 1 B, 2 C, 3 bar), 16 letters a word.
; A silence is noted as two bars in a row. P8 RIM, P13 RDY.
.config { in_base=8 out_base=13 out_count=1 set_base=13 set_count=1
          push_thresh=32 autopush=true in_shift_right=true }

    set pins, 0
    set pindirs, 1
    mov isr, null
    pull block                  ; go
    set pins, 1
    wait 1 pin 0
    set pins, 0
    jmp st
sa:
    set x, 0
sv:
    in x, 2
st:
    setr tmr, 40                ; about 88 ticks from the edge
    wait 1 edge 0 timeout nb
    jmp sa
nb:
    setr tmr, 22                ; 136
    wait 1 edge 0 timeout nc
    set x, 1
    jmp sv
nc:
    setr tmr, 43                ; 226
    wait 1 edge 0 timeout nd
    set x, 2
    jmp sv
nd:
    setr tmr, 145               ; 520
    wait 1 edge 0 timeout si
    set x, 3
    jmp sv
si:
    set x, 3
    in x, 2
    in x, 2
    set y, 15
fi:                             ; fill up, so that the last word goes out
    in null, 2
    jmp y-- fi
lo:                            ; over after a low of more than 500 ticks
    wait 0 pin 0
    setr tmr, 265
    wait 1 pin 0 timeout ov
    jmp lo
ov:
    irq set 0
stop:
    jmp stop
