; SEPTAL reader. P8-P10 L0-L2, P11 ASK, P13 GOT, P14 RDY.
; Pushes one word per group: the four postures, the first one in bits 11:9.
.config { in_base=8 set_base=13 set_count=2 in_shift_right=false push_thresh=12 }
.define GOT 1
.define RDY 2
    set pindirs, 3
    set pins, RDY
    jmp first
again:
    set pins, 0
    push iffull block
first:
    wait 1 gpio 11
    in pins, 3
    set pins, GOT
    wait 0 gpio 11
    in pins, 3
    jmp again
