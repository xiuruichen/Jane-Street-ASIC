; DMX512 transmitter: break, mark-after-break, start code and up to 512 slots.
;
; Instructions : 20 (of 256)
; Engines/pins : 1 engine. DMX data out = PIN (default P14), driven by the TX line
;                coder (idle high, NRZ); the break is a LINE_FORCE of the low level.
; Protocol     : 250 kbaud, frame = start (0) + 8 data LSB first + 2 stop bits.
;                Packet = BREAK (>= 92 us low) + MAB (>= 12 us high) + slot 0 (start
;                code, normally 0x00) + up to 512 channel slots.
; Config       : one tick = one bit = 4 us (div = fclk / 250000 = 240 clks); the
;                coder emits one NRZ slot per tick.
; Host         : first word of a packet = number of slots including the start code
;                (1..513); then one word per slot (low 8 bits). Preload the ring:
;                a mid-packet underrun idles the line and corrupts the packet.
; Timing       : break = 24 slots = 96 us (LINE_FORCE: 2 slots + a 22-tick filler),
;                MAB = 32 us (idle slot at the release + filler + pull + the first slot's setup),
;                slot = 11 bits + 1 idle mark bit = 48 us (the 12-tick loop is
;                slower than the 11-bit frame, so the coder idles one slot between
;                slots; the spec allows 0 to 1 s of mark time between slots, and
;                sigrok's decoder needs a mark bit to resync on the next start bit).
;                The break starts only after the previous packet has drained (the
;                queued force waits for an empty line buffer).
; Oracle       : sigrok-cli dmx512 (break, MAB, start code, channel data, errors).
;                Spec: ANSI E1.11-2008 (DMX512-A) transmitter minimums:
;                break >= 92 us, mark after break >= 12 us, 250 kbit/s, 2 stop bits.
.define PIN 14
.define FCLK 60000000
.define BREAK_D 21                  ; filler delay: break = 3 + BREAK_D slots
.define MAB_D 1
.define MARK_D 3                     ; loop = 9 + 3 = 12 ticks per slot

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=250000 fclk=FCLK
    out_shift_right=1
}
    set pins, 1
    set pindirs, 1
    cfg coder_tx mode=nrz idle en
.wrap_target
    pull block                      ; slot count
    mov x, osr
    sub x, 1                        ; the slot loop runs x + 1 times
    cfg line_force en               ; queue the break behind the previous packet
brk:
    jmp !ltx_empty brk              ; falls through one tick after the force starts
    nop [BREAK_D]                   ; hold the break
    cfg line_force 0                ; release: line returns high (MAB)
    nop [MAB_D]
slot:
    pull block
    in null, 1                      ; ISR = byte << 1: start bit 0 + 8 data bits
    in osr, 8
    in null, 23
    mov osr, isr
    out line, 9
    mov osr, ~null
    out line, 2                     ; two stop bits
    jmp x-- slot [MARK_D]
.wrap
