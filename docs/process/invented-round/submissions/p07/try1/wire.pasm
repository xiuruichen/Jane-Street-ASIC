; LARDER: the two hands. P0 A, P1 B (open drain), P8 STEP, P13 ECHO, P14 READY.
; Every step's raw levels go to engine 1. Engine 1 sends back what to pull (bits 0, 1) and a last mark (bit 2).
; From the host: a go word, then one word for each pair of kind and slot, in the order of the raw levels.
.config { in_base=0 out_base=0 out_count=2 set_base=13 set_count=2
          push_thresh=32 pull_thresh=32 in_shift_right=false out_shift_right=true }

    set pins, 0
    mov pindirs, null
    set pindirs, 3
    mov pins, null
    mov isr, null
    pull block                  ; go
    set pins, 2
    wait 1 gpio 8               ; step 1
    in pins, 2
    mov y, isr
    push block
    set pins, 1
    mov x, y
    add y, x
    add y, x
    wait 0 gpio 8               ; step 2
    in pins, 2
    mov x, isr
    push block
    add y, x                    ; 3 * kind + slot
    set x, 8
    sub x, y
p:
    pull block
    jmp y-- p
    mov y, osr                  ; the word for this request
q:
    jmp x-- q1
    jmp q2
q1:
    pull block
    jmp q
q2:
    set pins, 0
    set x, 3
rq:                             ; steps 3 to 10
    wait 1 gpio 8
    in pins, 2
    push block
    set pins, 1
    wait 0 gpio 8
    in pins, 2
    push block
    set pins, 0
    jmp x-- rq
    mov isr, y
    push block
rp:                             ; steps 11 to 20, or 11 and 12
    wait 1 gpio 8
    pull block
    out pindirs, 2 [21]
    set pins, 1
    wait 0 gpio 8
    pull block
    out pindirs, 2 [21]
    set pins, 0
    out x, 1
    jmp !x rp
    irq set 0
stop:
    jmp stop
