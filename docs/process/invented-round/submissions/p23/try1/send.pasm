; Larder Link, sender (engine 0). UP P0, BAY P1.
; Queue: words of digits, 3 bits each, first digit lowest, a 1 above the last digit; word 0 = send the tail.
; Flag 1: the word just read is no frame, HELD came. Flag 2: the frame that ends is the SEAL.
.config { out_base=0 out_count=2 set_base=0 set_count=1 push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }
.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
    mov pins, null
    mov pindirs, ~null
    pull block
    set x, 2
    mov pins, x
    setr tmr, 90
frame:
    set x, 8                    ; fence
pair:
    tw
    set pins, 1
    setr tmr, 21
    mov y, x
    sub x, 3
    mov x, ::x
    and x, 1
    jmp x-- hs
    sub y, 3
    mov x, y
    sub x, 3
    mov x, ::x
    and x, 1
    jmp x-- hm
    sub y, 3
    tw
    nop [31]
    jmp low
hm:
    tw
    nop [15]
    jmp low
hs:
    tw
    nop
    jmp low
low:
    set pins, 0
    jmp !y l0
    sub y, 1
    jmp !y l1
    setr tmr, 50
    jmp nd
l1:
    setr tmr, 34
    jmp nd
l0:
    setr tmr, 20
nd:
    mov x, osr
    sub x, 1
    jmp !x nw
    out x, 3
    jmp pair
nw:
    pull block
    mov x, osr
    jmp !x tail
    out x, 3
    jmp pair
tail:
    tw
    set pins, 1 [31]
    nop [31]
    nop [15]
    set pins, 0
    wait 1 irq 2 timeout top
    nop [31]
    nop [31]
    nop [15]
    jmp close
top:
    pull block
    nop [13]
    wait 1 irq 1 timeout frame
    nop [7]
close:
    mov pins, null
    irq set 0
stop:
    jmp stop
