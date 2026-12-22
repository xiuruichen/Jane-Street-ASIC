; Oregon Scientific v3.0 weather sensor transmitter on an OOK 433 MHz module, Manchester coded at 1024 bit/s.
;
; Instructions : 18 (of 256)
; Engines/pins : 1 engine. OOK data PIN = P14 (uo_out[4]), high = carrier on, idle low.
; Protocol     : a packet is 24 preamble ones, the sync nibble 0101, then the message nibbles (sensor ID, channel, rolling code,
;                flags, measurement, checksum), each nibble sent least significant bit first. A bit is two half-bit slots of
;                488.28 us; the inverted Manchester coder sends a 1 as high then low (the convention of the sigrok OOK decoder: a bit starts with an edge). After the packet the line idles low
;                for a gap of 32 ticks (15.6 ms) once the buffered bits are out before the next word group is taken.
; Host         : TX word 0 = number of message bits minus one (at most 255), then ceil(bits / 32) data words in stream order, least
;                significant bit first, the unused top bits ignored. The host packs the nibbles and the checksum (the nibble sum
;                of the checked nibbles, least significant nibble first). Queue a whole packet, then START; send each repeat the same way.
; Timing       : tick = one half-bit = 488.28 us (div = fclk / 2048); a bit period is 976.6 us (1024 Hz).
; Oracle       : sigrok-cli ook (Manchester) + ook_oregon decode sensor ID, channel, battery, temperature, humidity and the checksum
;                (OK/BAD); an independent Manchester slot model written in the test is compared with the trace edge by edge.
.define PIN 14
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    out_shift_right=1
    autopull=1 pull_thresh=32
    baud=2048 fclk=FCLK
}
    cfg coder_tx mode=manch_inv en
.wrap_target
    pull block
    out y, 8                        ; message bits - 1
    set x, 0xFFFF
    mov osr, x
    out line, 16                    ; preamble: 24 ones
    mov osr, x
    out line, 8
    set x, 0x000A
    mov osr, x
    out line, 4                     ; sync 0101, first bit first
    out null, 28                    ; the OSR counts as empty: the first data bit autopulls the first data word
bit:
    out line, 1                     ; two ticks per bit, the coder takes one bit per two ticks
    jmp y-- bit
    cfg line_force en               ; queued behind the buffered bits: the line idles low for the packet gap
    set x, 95                       ; the 32 bit line buffer drains first (64 ticks), then 32 ticks of idle
gap:
    jmp x-- gap
    cfg line_force 0
.wrap
