; Seven-segment driver. One word per state: [7:0] segments a..g,dp, [8] report when shown.
.config { div=30 out_base=0 out_count=8 set_base=0 set_count=8 }
    set pins, 0
    set pindirs, 0xFF
next:
    pull block
    mov pins, osr [31]          ; all eight pins in one clock, held at least 960 clocks
    out null, 8
    out x, 1
    jmp !x next
    push block                  ; the blank that ends the transaction is on the pins
    jmp next
