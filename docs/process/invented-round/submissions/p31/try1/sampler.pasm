; SKIVE receiver, sampling engine (E0). P8 LINE.
; After a high pulse that is longer than any stray pulse it takes the level of LINE every 6 clocks, oldest sample in bit 0.
.config { in_base=8 jmp_pin=8 autopush=1 push_thresh=32 in_shift_right=true }
    mov isr, null
top:
    wait 1 pin 0 [31]
    nop [31]
    nop [31]
    nop [15]
    jmp pin go
    jmp top
.wrap_target
go:
    in pins, 1 [2]
.wrap
