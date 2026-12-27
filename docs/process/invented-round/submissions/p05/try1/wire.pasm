; Selvedge head, wire engine (E0). P0/P1 rails P/Q (only pulled low, by OE), P8 CLK, P13 RDY. One tick = 2 clocks.
; To E1: one word per row, cells in bits 26:22 (column 0 highest), bit 1 = parity of the ones, bit 0 = 0.
;        Word 1 = the closing Mark in its right place, word 3 = damaged.
; Queue from the host: replies 0 to 6 of two words, reply 7 of one word, whose rest comes from E1.
;        A reply: 11 unused bits, cells - 1 (6 bits), cells.
; Flags: 0-2 number of the reply, 5 E1 wants to reply, 6 exchange is over.
.config { in_base=0 out_base=0 out_count=2 set_base=13 set_count=1
          in_shift_right=false out_shift_right=false autopull=1 pull_thresh=32 push_thresh=5 }

.macro cell mark
    wait 1 gpio 8
    mov x, pins
    and x, 3
    jmp !x \mark
    xor y, x
    in x, 1
    sub x, 3
    jmp !x bad
    wait 0 gpio 8
.endm

    mov osr, null
    out null, 32
    mov isr, null
    set pindirs, 1
    set pins, 1
    wait 1 gpio 8
    set pins, 0
    wait 0 gpio 8
row:
    set y, 0
    cell done
more:
    cell badmark
    jmp isrf full
    jmp more
full:
    in null, 20
    in y, 1
    in null, 1
    push block
    jmp row

bad:
    set x, 3
    mov isr, x
    push block
skip:
    wait 0 gpio 8
    wait 1 gpio 8
    mov x, pins
    and x, 3
    jmp !x silent
    jmp skip
badmark:
    set x, 3
    mov isr, x
    push block
silent:
    wait 0 gpio 8
over:
    irq set 6
stop:
    jmp stop

done:
    set x, 1
    mov isr, x
    push block
    set x, 0
    wait 1 irq 0 timeout no0
    add x, 1
no0:
    wait 1 irq 1 timeout no1
    add x, 2
no1:
    wait 1 irq 2 timeout no2
    add x, 4
no2:
    jmp x-- pass
    jmp found
pass:
    out null, 32
    out null, 32
    jmp x-- pass
found:
    out null, 11
    out y, 6
    wait 0 gpio 8 [29]
    wait 1 irq 5 timeout over
    mov pindirs, ~null
next:
    out x, 1
    add x, 1
    wait 1 gpio 8
    wait 0 gpio 8
    mov pindirs, x
    jmp y-- next
    wait 1 gpio 8
    wait 0 gpio 8
    mov pindirs, ~null
    wait 1 gpio 8
    wait 0 gpio 8
    mov pindirs, null
    jmp over
