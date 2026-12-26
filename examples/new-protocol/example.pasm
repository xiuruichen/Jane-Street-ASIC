; A protocol that does not exist: 16-bit sync word, data bytes, CRC-8, then a gap.
; One wire, MSB first. Change the lines marked EDIT, then run run.py again.
.define PIN 14                  ; uo_out[4]
.define BAUD 2000000            ; EDIT: bit rate
.define SYNC 0x2DD4             ; EDIT: the word that starts a frame
.define GAP 20                  ; EDIT: idle time after a frame, in ticks

.config {
    out_base=PIN out_count=1 set_base=PIN set_count=1
    baud=BAUD ticks_per_bit=2   ; two ticks per bit: Manchester needs one tick for each half
    out_shift_right=0           ; MSB first
}
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=manch idle en     ; EDIT: mode=manch_inv swaps the two halves of a bit
.wrap_target
    pull block                  ; the host sends: number of data bytes - 1
    mov x, osr
    set y, SYNC
    mov osr, y
    out null, 16                ; the sync word sits in the low half of the 32-bit word
    crc reset
    out line, 16
    crc enable                  ; the CRC unit now sees every bit that goes to the line
next_byte:
    pull block                  ; the host sends each data byte in bits 31..24
    out line, 8
    jmp x-- next_byte
    crc emit                    ; the CRC follows the data
    crc disable
drain:
    jmp !ltx_empty drain        ; wait until the last bit has left
    set x, GAP
gap:
    jmp x-- gap
.wrap
