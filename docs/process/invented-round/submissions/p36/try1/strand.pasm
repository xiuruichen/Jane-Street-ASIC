; PLAIT: the strand pair at every rising edge of CK, two bits each, 16 a word; at the end the rest and the count.
; P8 SA, P9 SB, P10 CK, P13 RDY
.config { in_base=8 set_base=13 set_count=1 push_thresh=32 autopush=true in_shift_right=true }

    set pins, 0
    set pindirs, 1
    mov isr, null
    set y, 0
    pull block                  ; go
    set pins, 1
    wait 1 gpio 10
    in pins, 2
    set pins, 0
    jmp hi
lo:
    in pins, 2
hi:
    add y, 1
    wait 0 gpio 10
    setr tmr, 300
    wait 1 gpio 10 timeout ov
    jmp lo
ov:
    push block
    in y, 32
    irq set 0
stop:
    jmp stop
