; Solight TE44 / TE66, EMOS E0107T temperature sensor frame (433.92 MHz OOK), pulse-distance coded (PPM), with CRC-8.
;
; Instructions : 128 (of 256)
; Engines/pins : 1 engine. RF output PIN = P14 (SET PINS), idle low, high = mark. Line coder sink = P15 (CRC taps only).
; Protocol     : rows of 37 bits, sent MSB first. Each bit is a mark (516 us) followed by a gap: 0 = 972 us, 1 = 1932 us.
;                A row is b0 (id), b1 (battery, channel, temp high nibble), b2 (temp low byte), 1111, CRC-8 (8 bits),
;                then a 0 bit (separator). The row ends with a 512 us mark and a 3880 us gap.
; Host         : one 32-bit TX word per row: b0 b1 b2 in bits [31:8], 0xF0 in bits [7:0] (its 1111 nibble is sent, its 0000
;                pad is not). The engine adds the CRC and the separator. The host pushes one word per row.
; CRC          : crc_a = CRC8_MAXIM (poly 0x31, init 0). The protocol CRC starts at 0x6c, so the engine first feeds one
;                virtual prefix byte PREFIX (crc8(PREFIX) = 0x6c), then the 32 bits b0 b1 b2 0xF0. The wire CRC is the
;                raw register: `in crc, 8` then `mov osr, ::isr` gives MSB-first wire order.
; Timing       : tick = 4 us (div 240 clks at 60 MHz). Bit mark 129 ticks (516 us), separator mark 128 ticks (512 us).
;                Bit gap tuned to 972 us (0) and 1932 us (1). Row gap tuned to 3880 us (measured on the wire). rtl_433 has no PPM tolerance: a gap under 1452 us is 0, 1452..3000 us is 1.
; Assumptions  : (1) the host pushes one word per row and keeps pushing while the device is on; (2) PREFIX is a protocol
;                constant (the same for every device), not a key.
; Oracle       : rtl_433 25.12 decoder id 85 (solight_te44.c, "Solight TE44/TE66, EMOS E0107T, NX-6876-917"): row 37 bits,
;                const 1111, CRC-8 residue zero with init 0x6c. Source: rtl_433 src/devices/solight_te44.c, tag 25.12.
.define PIN 14
.define FCLK 60000000
.define PREFIX 43

.config { set_base=PIN set_count=1 out_shift_right=0 div=FCLK / 250000 crc_a=CRC8_MAXIM }

    set pindirs, 1
    set pins, 0
    cfg coder_tx mode=nrz idle en
row:
    pull block
    mov x, osr
    crc reset
    crc enable
    set y, PREFIX
    mov osr, y
    out null, 24
    out line, 8
    mov osr, x
    out line, 32
    crc disable
    mov isr, null
    in crc, 8
    mov osr, x
    out x, 1
    set y, 27                       ; a: 28 payload bits b0 b1 b2 1111
a_mark:
    set pins, 1 [31]
    nop [31]
    nop [31]
    nop [31]
    jmp !x a_zero
a_one:
    set pins, 0 [0]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [29]
    out x, 1
    jmp y--, a_mark
    jmp b_start
a_zero:
    set pins, 0 [16]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    out x, 1
    jmp y--, a_mark
    jmp b_start
b_start:
    mov osr, ::isr
    out null, 24
    out x, 1
    set y, 8   ; b: 8 CRC bits + separator 0
b_mark:
    set pins, 1 [31]
    nop [31]
    nop [31]
    nop [31]
    jmp !x b_zero
b_one:
    set pins, 0 [0]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [29]
    out x, 1
    jmp y--, b_mark
    jmp sep
b_zero:
    set pins, 0 [16]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    out x, 1
    jmp y--, b_mark
    jmp sep
sep:
    set pins, 1 [31]
    nop [31]
    nop [31]
    nop [31]
    set pins, 0 [10]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    nop [31]
    jmp row
