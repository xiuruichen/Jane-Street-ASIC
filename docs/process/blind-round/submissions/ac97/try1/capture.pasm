; AC-link input. After a command (flag 0) takes positions 16 to 55 of the frame after the command frame.
; Flag 1 marks tick 2 of every frame. Position p is taken at tick p + 2.
.config { div_int=4 div_frac=226 in_base=3 in_shift_right=0 autopush=1 }
next:
    wait 1 irq 0
    irq clear 1
    wait 1 irq 1                ; command frame
    wait 1 irq 1 [14]           ; frame with the answer
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    in pins, 1
    push block
    jmp next
