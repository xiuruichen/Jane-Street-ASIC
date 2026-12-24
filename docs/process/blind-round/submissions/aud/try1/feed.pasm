; Collects the two words of a branch and hands them to the trace engine back to back.
.config { div=2 }
next:
    pull block
    mov x, osr
    pull block
    mov isr, x
    push block
    mov isr, osr
    push block
    jmp next
