; Instructions : 46 (of 256)
; Engines/pins : 2 engines: this program on engine 1, input pin SDATA_IN (P3, IN base). Flags and IRQs shared with ac97_link.pasm on engine 0.
; Timing       : same divider as ac97_link.pasm (4 + 226/256 clocks).
; Oracle       : published blind-round judge(s) ac97 (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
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
