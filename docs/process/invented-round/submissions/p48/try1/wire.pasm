; CISTERN cartridge, wire engine (E0). P0 LINE (only pulled low, by OE), P13 RDY. One tick = 2 clocks.
; To E1 after every hinge edge: the last eight nibbles received, the newest in bits 3:0.
; Queue: two words of the host, then words of E1. During the mark of the reply every word is sent back to E1
; (E1 uses that as its memory) until a flag announces the header of the reply.
; Reply words: header (4 nibbles), body (8), check (2), first nibble highest. Each nibble also goes to E1 for the sum.
; Flags: 0 last nibble before the check, 1 reply / header comes / cut, 2 over, 3 nod, 4 reply has a body, 6 check is there.
.config { in_base=0 out_base=0 out_count=1 set_base=13 set_count=1 jmp_pin=0
          in_shift_right=false out_shift_right=false }

.macro nibble                           ; four samples, then the hinge edge
    in pins, 1 [29]
    in pins, 1 [29]
    in pins, 1 [29]
    in pins, 1
    setr tmr, 170
    jmp pin \@h
    wait 1 pin 0 timeout cut
    jmp \@go
\@h:
    wait 0 pin 0 timeout cut
    nop
\@go:
    mov osr, isr
    push block
    mov isr, osr
.endm

    mov isr, null
    set pindirs, 1
    set pins, 1
    wait 0 pin 0 [20]
    set pins, 0
    set y, 3
    wait 1 pin 0 [31]
    nop [8]
first:
    nibble
    jmp y-- more
    mov x, isr
    and x, 15
    mov y, x
    add y, x
    add y, 2                            ; groups that follow
rest:
    sub y, 2
    jmp !y last
    nop
back:
    add y, 1
    nop [27]
    nibble
    jmp !y end
    jmp rest
more:
    nop [31]
    nop [2]
    jmp first
last:
    irq set 0
    jmp back

cut:
    irq set 1
over:
    irq set 2
stop:
    jmp stop

end:
    setr tmr, 0
    nop [31]
    nop [6]
    wait 1 pin 0 [31]
    nop [15]
    wait 1 irq 1 timeout over
    mov pindirs, ~null
    setr tmr, 192
echo:
    pull block
    jmp irq_set header
    mov isr, osr
    push block
    jmp echo
header:
    irq clear 1
mark:
    jmp tmr_z gap
    jmp mark
gap:
    mov pindirs, null [25]
    set y, 3
send:
    mov isr, osr
    push block
    out x, 1
    mov pindirs, ~x [28]
    out x, 1
    mov pindirs, ~x [28]
    out x, 1
    mov pindirs, ~x [28]
    out x, 1
    mov pindirs, ~x [29]
    mov pindirs, x [21]
    jmp y-- pad
    wait 1 irq 4 timeout nobody
    pull block
    set y, 7
    jmp send
pad:
    jmp send [3]
nobody:
    wait 1 irq 6 timeout tail
    pull block
    set y, 1
    jmp send
tail:
    nop [3]
    mov pindirs, ~null [29]
    mov pindirs, null [7]
    setr tmr, 117
    wait 0 pin 0 timeout over
    wait 1 pin 0
    irq set 3
    jmp over
