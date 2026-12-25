; Instructions : 8 (of 256)
; Engines/pins : 2 engines: this program on engine 1, no pins. Takes the two words of a branch from the host and hands them to aud_trace.pasm (rx_dest 0).
; Timing       : divider 2.
; Oracle       : published blind-round judge(s) aud (docs/process/blind-round/tests, read-only), on the model and RTL
; Spec         : none cited by the submission
; Written blind: by an author that never saw the judge or this repository's firmware; results in docs/process/blind-round/results.md
;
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
