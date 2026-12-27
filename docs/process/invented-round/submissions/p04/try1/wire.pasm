; Dramline, wire engine (E0). LINE = P0, pulled low by OE. One tick here = 2 clocks = 2 ticks of the sheet.
; Forever: send a message, then receive one.
; To send: words with two bytes in bits 15:0 and bit 16 = 1 if another word follows. Every word is copied to E1.
; Received: bytes packed into words (first byte lowest), then one more word with the rest in its top bits.
; Flags: 2 a message was received (after the last edge), 3 a message was sent.
.config { in_base=0 out_base=0 out_count=1 jmp_pin=0 in_shift_right=true out_shift_right=true
          autopush=true push_thresh=32 pull_thresh=16 }
send:
    pull block
    mov isr, osr
    push block
    mov pindirs, ~null
    set x, 4
low:
    jmp x-- low [30]
    set y, 0                            ; class of the anchor
run:                                    ; a run lasts 30 + 20 * class
    mov pindirs, ~pindirs
    mov x, y
long:
    jmp !x next
    jmp x-- long [18]
next:
    jmp osre refill
    nop [5]
go:
    out x, 2
    add y, x
    add y, 1
    mov x, y
    add x, 3
    and x, 8
    jmp !x small
    sub y, 5
small:
    jmp run [11]
refill:
    mov x, osr
    jmp !x closer
    pull block
    mov isr, osr
    push block
    jmp go
closer:
    nop [23]
    mov pindirs, ~null
    set x, 6
close:
    jmp x-- close [28]
    nop [4]
    mov pindirs, null [7]
    irq set 3

    mov isr, null
    wait 0 pin 0
    wait 1 pin 0 [4]
    wait 0 pin 0
    set y, 4 [8]                        ; Y = 4 - class of the run before
data:
    set x, 4 [9]
slot:
    setr tmr, 17
    wait 1 edge any timeout later
    jmp got
later:
    jmp x-- slot
    push block                          ; longer than any data run: the closer
    wait 1 pin 0
    irq set 2
    nop [31]
    nop [15]
    jmp send
got:                                    ; X = 4 - class
    mov osr, x
    add y, 4
    sub y, x
    mov x, y
    and x, 12
    jmp !x plain
    sub y, 5
plain:
    in y, 2
    mov y, osr
    jmp data
