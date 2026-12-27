; SKIVE receiver, READY and end of the message (E1). P8 LINE, P13 READY. One tick = 2 clocks.
; Flag 0: LINE has been low for more than 560 clocks after a start mark.
.config { in_base=8 jmp_pin=8 set_base=13 set_count=1 }
    set pindirs, 1
    set pins, 1
top:
    wait 1 pin 0 [31]
    nop [31]
    nop [31]
    nop [15]
    jmp pin mark
    jmp top
mark:
    set pins, 0
high:
    set x, 144
low:
    jmp pin high
    jmp x-- low
    irq set 0
stop:
    jmp stop
