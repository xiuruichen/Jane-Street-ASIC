; LADLE cartridge, wire engine (E0). P0 LINE (only pulled low, by OE; low = 1), side P13 BEAT, P14 RDY. One tick = 2 clocks.
; Queue from the host: badge, stock (2), heat | wear, card 0, 1 | card 2, 3 | card 4, 5, end mark in bit 31.
; Then from E1: header, body, check of the reply, one byte per word.
; To E1, for every byte of the request: the rest of the hail (its byte in bits 7:0), the hub's byte in bits 31:24;
; then the words of the queue that were not used.
; Flags: 2 end of the seal, 0 end of the reply.
.side_set 1
.config { in_base=0 out_base=0 out_count=1 set_base=14 set_count=1 side_base=13
          in_shift_right=true out_shift_right=true pull_thresh=32 }

.macro beats                            ; X = 7: one byte in both directions
\@b:
    mov pindirs, null side 1 [1]
    nop side 1 [22]
    in pins, 1 side 1 [4]
    nop
    out pindirs, 1 [27]
    jmp x-- \@b
.endm

    set pindirs, 1
    set pins, 1
    wait 0 pin 0 [15]
    set pins, 0 [31]
    nop [31]
    pull block
    mov isr, osr [7]
    push block
    set x, 7
    beats
    mov isr, ~isr
    jtab count-1, 29, 3
count:
    jmp one
    jmp two
    jmp three
    set y, 3
    jmp go
one:
    set y, 0
    jmp go
two:
    set y, 1
    jmp go
three:
    set y, 2
go:
    push block
body:
    pull ifempty block
    mov isr, osr
    push block
    set x, 7
    beats
    mov isr, ~isr
    push block
    jmp y-- body
    mov pindirs, null
rest:                                   ; what is left of the queue
    pull block
    mov isr, osr
    push block
    out null, 31
    out x, 1
    jmp !x rest
    wait 0 pin 0
    wait 1 pin 0
    irq set 2 [31]
    nop [7]
    pull block                          ; header of the reply
    mov isr, osr
    out null, 5
    out y, 3
    add y, 1
    mov osr, isr
byte:
    set x, 7
    beats
    jmp y-- next
    mov pindirs, null
    irq set 0
stop:
    jmp stop
next:
    pull block
    jmp byte
