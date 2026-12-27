; OSTLER, wire engine (E0). P0 LEFT, P1 RIGHT (only pulled low, by OE), side P13 BEAT. One tick = 2 clocks.
; Lane code of a symbol: bit 0 = LEFT low, bit 1 = RIGHT low, so symbol s is s + 1 and 0 is none.
; Queue: the parameter word for E1, then three times the bid (16 + 4 symbols in two words).
; To E1: the parameter word; at the first nod the number of bids left (all ones: three bids failed);
;        for each answer ten pairs (first code * 4 + second code) and the end word 16.
; Flags from E1: 1 TAKE, 2 LEAVE, 3 damaged, 4 no verdict. For the host: 0 over, 5 the last failure was a refusal.
.side_set 1
.config { in_base=0 out_base=0 out_count=2 set_base=0 set_count=2 side_base=13
          in_shift_right=false out_shift_right=true autopull=true pull_thresh=32 }

    set pins, 0
    set pindirs, 0
    pull block
    mov isr, osr
    push block
    set y, 2
bid:
    pull block
    set x, 19
sym:
    out pindirs, 2 side 0 [19]
    nop side 1 [18]
    jmp x-- sym side 1
    set pindirs, 0 side 0 [9]       ; last fall
    setr tmr, 300
look:
    mov isr, pins
    jtab react, 0, 2
react:
    jmp nod
    jmp refusal
    jmp nod
    jmp tmr_z silence
    jmp look
refusal:
    irq set 5
    wait 1 pin 1
    jmp again
silence:
    irq clear 5
again:
    set x, 150
rest:
    jmp x-- rest
    jmp y-- bid
    mov isr, y
    push block
over:
    irq set 0
stop:
    jmp stop

nod:
    mov isr, y
    push block
    set y, 2                        ; AGAINs left
read:
    set x, 9 [31]
    nop [28]
pair:
    mov osr, ~pins side 1
    in osr, 2 side 1 [18]
    nop side 0 [19]
    mov osr, ~pins side 1
    in osr, 2 side 1
    push block side 1 [17]
    nop side 0 [18]
    jmp x-- pair side 0
    set x, 16
    mov isr, x
    push block
poll:
    wait 1 irq 1 timeout poll2
    set x, 445
    jmp verdict
poll2:
    wait 1 irq 2 timeout poll3
leave:
    set x, 374
    jmp verdict
poll3:
    wait 1 irq 4 timeout poll4
    jmp over
poll4:
    wait 1 irq 3 timeout poll
    jmp y-- repeat
    jmp leave
repeat:
    set x, 174
verdict:                            ; four lane codes, then 1 if the exchange ends here
    mov osr, x
    set x, 3
    out pindirs, 2 [10]
    jmp high
vsym:
    out pindirs, 2 side 0 [19]
high:
    nop side 1 [18]
    jmp x-- vsym side 1
    set pindirs, 0 side 0 [9]
    out x, 1
    jmp !x renod
    jmp over
renod:
    wait 0 pin 0
    jmp read
