; TENDRIL, judging engine (E1). Queue: from E0, see there. The line coder on the unused pin P7 feeds the CRC.
; All pairs of the answer, check included, go through the CRC with start value 0; the end value then depends only on
; the true start value and the length, so the host knows it beforehand.
.config { out_base=7 out_count=1 push_thresh=16 pull_thresh=32 in_shift_right=true out_shift_right=true }
    cfg coder_tx mode=nrz en
    crc enable
fresh:
    crc reset
    mov isr, null
    set y, 0
pair:
    pull block
    mov x, osr
    and x, 0xFFFF
    jmp x-- word
    out null, 30
    out x, 2
    sub x, y
    add y, x
    mov osr, x
    out line, 2
    jmp isrf pair
    in x, 2
    jmp pair
word:
    jmp !x short                ; abandoned
    in crc, 12
    in null, 1                  ; ISR: check 30..19, note 18..11, code 10..7, tag 6..3
    mov x, isr
    mov y, osr
    xor x, y
    mov osr, x                  ; the same with check and tag 0 if right, attempt in 2..0
    mov isr, null
    out y, 3                    ; 4 + attempt
    out x, 4
    jmp x-- bad
    mov x, osr
    and x, 0xFFF
    mov isr, x                  ; note, code
    out null, 12
    mov x, osr
    jmp x-- bad
    mov osr, isr
    mov isr, null
    out x, 4
    sub x, 5
    jmp !x keep
    sub x, 4
    jmp !x quit
    sub x, 1
    jmp x-- bad2
    mov isr, osr                ; busy: note
    jmp bad2
bad:
    mov isr, null
bad2:
    sub y, 7
    jmp !y quit
    irq set 3
    jmp end
keep:
    irq set 1
    jmp end
quit:
    irq set 2
end:
    pull block
    mov x, osr
    sub x, 1
    jmp !x short
    mov x, isr
    jmp !x short
busy:
    nop [30]
    jmp x-- busy
    setr tmr, 60
    jmp pause
short:
    setr tmr, 290
pause:
    wait 1 irq 7 timeout done
done:
    irq set 5
    jmp fresh
