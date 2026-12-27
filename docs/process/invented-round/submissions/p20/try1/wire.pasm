; HAGGLE, wire engine. LINE P7. OE bit 0: AGAIN already sent. Y: the word of the host for engine 1.
; Queue: ASK in two words, the word for engine 1, then what engine 1 sends.
.config { in_base=7 out_base=0 out_count=16 set_base=7 set_count=1
          push_thresh=32 pull_thresh=32 in_shift_right=true out_shift_right=true }

.macro tw
    wait 1 irq 7 timeout \@t
\@t:
.endm
.macro cell
    tw
    in pins, 1
    setr tmr, 27
.endm
.macro relay                    ; a word of engine 1 goes back to it
    mov x, isr
    pull block
    mov isr, osr
    push block
    mov isr, x
.endm

    mov pins, null
    mov pindirs, null
    mov isr, null
    in null, 32                 ; full ISR = first word of ASK
    pull block
send:
    mov osr, ::osr
    set pindirs, 1
    setr tmr, 117
    tw
    set pindirs, 0
    setr tmr, 57
sp:
    out x, 2
    jmp !x s00
    sub x, 1
    jmp !x s10
    sub x, 1
    jmp !x s01
    tw
    set pindirs, 0 [29]
    set pindirs, 0 [29]
    set pindirs, 1
    jmp sn
s00:
    tw
    set pindirs, 1 [29]
    set pindirs, 0 [29]
    set pindirs, 0
    jmp sn
s01:
    tw
    set pindirs, 1 [29]
    set pindirs, 1 [29]
    set pindirs, 0
    jmp sn
s10:
    tw
    set pindirs, 0 [29]
    set pindirs, 1 [29]
    set pindirs, 0
    jmp sn
sn:
    setr tmr, 26
    jmp osre sd
    jmp sp
sd:
    jmp isrf more
    tw
    set pindirs, 1 [29]
    set pindirs, 0 [5]          ; last rising edge
    wait 1 irq 3 timeout listen
over:
    irq set 0
stop:
    jmp stop
more:
    mov isr, null
    pull block
    mov osr, ::osr
    out null, 16
    jmp sp

listen:
    mov x, pindirs
    and x, 2
    jmp x-- hear
    pull block                  ; only after ASK
    mov y, osr
    mov x, pindirs
    or x, 2
    mov pindirs, x
hear:
    setr tmr, 375
    wait 0 pin 0 timeout over
    setr tmr, 191
    set x, 7
n8:
    cell
    cell
    cell
    cell
    cell
    cell
    push block
    jmp x-- n8
    cell
    mov x, isr
    mov isr, y
    push block
    mov isr, x
    cell
    relay
    cell
    cell
    relay
    cell
    cell
    push block
    set x, 2
n3:
    cell
    cell
    cell
    cell
    cell
    cell
    push block
    jmp x-- n3
    setr tmr, 84
    pull block
    mov isr, osr
    pull block
    tw
    wait 1 irq 1 timeout fit
    mov x, pindirs
    and x, 1
    jmp x-- over
    mov x, pindirs
    or x, 1
    mov pindirs, x
    jmp sa
fit:
    wait 1 irq 2 timeout over
    mov osr, isr
sa:
    mov isr, null
    jmp send
