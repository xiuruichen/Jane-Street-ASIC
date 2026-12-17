; USB Power Delivery physical layer: BMC (biphase mark) transmitter at 300 kbit/s with 4b5b symbols, preamble, ordered sets and EOP.
;
; Instructions : 139 (of 256)
; Engines/pins : 1 engine. CC = P14 (uo_out[4]) through the TX line coder in NRZI mode (a 0 slot toggles the line).
; Protocol     : a packet is a 64 bit preamble (0101...), a start-of-packet ordered set of four K-code symbols (SOP = Sync-1 x3 + Sync-2,
;                SOP' = Sync-1 Sync-1 Sync-3 Sync-3, Hard Reset = RST-1 x3 + RST-2), the message as 4b5b data symbols (each byte low nibble
;                first, little-endian header, data objects and CRC-32) and an EOP K-code. Biphase mark: every bit cell begins with a
;                transition and a 1 has a second transition in the middle, so every 5 bit symbol is 10 half-bit slots: slot 2i
;                always toggles, slot 2i+1 toggles for a 1. The host supplies the header, the data objects and the CRC-32 as nibbles.
; Host         : one word per symbol: 0-15 = a data nibble, 16 = EOP, 17 = START (the preamble), 18 = Sync-1, 19 = Sync-2, 20 = Sync-3,
;                21 = RST-1, 22 = RST-2, 23 = IDLE (the 25 us gap, also part of EOP). A packet is START, four ordered-set symbols, the nibbles and EOP (a hard reset is START, the four RST symbols
;                and IDLE). EOP is followed by one extra toggling cell so the last bit always ends in a measurable edge, then the idle gap.
; Timing       : tick = one half-bit slot = 1.667 us = 100 clks at 60 MHz (300 kbit/s). The loop takes 9 ticks per symbol of 10 slots.
; Oracle       : sigrok-cli usb_power_delivery decodes the full message (type, header, data objects, PDO text, CRC, EOP) and flags a bad
;                CRC or a missing EOP; the test also holds an independent 4b5b table and BMC encoder written from the PD specification,
;                compared edge by edge with the trace.
.define DIV 100

.config {
    out_base=14 out_count=1
    set_base=14 set_count=1
    div=DIV
    out_shift_right=1
}
    set pins, 0
    set pindirs, 1
    cfg coder_tx mode=nrzi en
.wrap_target
loop:
    pull block
    out isr, 5
    jtab tbl, 0, 5
tbl:
    jmp s0
    jmp s1
    jmp s2
    jmp s3
    jmp s4
    jmp s5
    jmp s6
    jmp s7
    jmp s8
    jmp s9
    jmp s10
    jmp s11
    jmp s12
    jmp s13
    jmp s14
    jmp s15
    jmp s16
    jmp s17
    jmp s18
    jmp s19
    jmp s20
    jmp s21
    jmp s22
    jmp s23
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
    jmp loop                        ; not a symbol
s0:
    set x, 2                ; nibble 0 = 11110
    mov osr, x
    out line, 10
    jmp loop
s1:
    set x, 552                ; nibble 1 = 01001
    mov osr, x
    out line, 10
    jmp loop
s2:
    set x, 138                ; nibble 2 = 10100
    mov osr, x
    out line, 10
    jmp loop
s3:
    set x, 136                ; nibble 3 = 10101
    mov osr, x
    out line, 10
    jmp loop
s4:
    set x, 546                ; nibble 4 = 01010
    mov osr, x
    out line, 10
    jmp loop
s5:
    set x, 544                ; nibble 5 = 01011
    mov osr, x
    out line, 10
    jmp loop
s6:
    set x, 514                ; nibble 6 = 01110
    mov osr, x
    out line, 10
    jmp loop
s7:
    set x, 512                ; nibble 7 = 01111
    mov osr, x
    out line, 10
    jmp loop
s8:
    set x, 162                ; nibble 8 = 10010
    mov osr, x
    out line, 10
    jmp loop
s9:
    set x, 160                ; nibble 9 = 10011
    mov osr, x
    out line, 10
    jmp loop
s10:
    set x, 130                ; nibble A = 10110
    mov osr, x
    out line, 10
    jmp loop
s11:
    set x, 128                ; nibble B = 10111
    mov osr, x
    out line, 10
    jmp loop
s12:
    set x, 34                ; nibble C = 11010
    mov osr, x
    out line, 10
    jmp loop
s13:
    set x, 32                ; nibble D = 11011
    mov osr, x
    out line, 10
    jmp loop
s14:
    set x, 10                ; nibble E = 11100
    mov osr, x
    out line, 10
    jmp loop
s15:
    set x, 8                ; nibble F = 11101
    mov osr, x
    out line, 10
    jmp loop
s16:
    set x, 520                ; EOP = 01101
    mov osr, x
    out line, 10
    jmp s23
s18:
    set x, 42                ; SYNC1 = 11000
    mov osr, x
    out line, 10
    jmp loop
s19:
    set x, 168                ; SYNC2 = 10001
    mov osr, x
    out line, 10
    jmp loop
s20:
    set x, 642                ; SYNC3 = 00110
    mov osr, x
    out line, 10
    jmp loop
s21:
    set x, 640                ; RST1 = 00111
    mov osr, x
    out line, 10
    jmp loop
s22:
    set x, 40                ; RST2 = 11001
    mov osr, x
    out line, 10
    jmp loop
s23:
    set x, 2                        ; one more cell that only toggles: the last bit of a packet always ends in an edge a receiver can measure
    mov osr, x
    out line, 2
    cfg line_force en               ; queued behind the buffered slots: the line is idle for the 25 us inter-frame gap
    set y, 40
gap:
    jmp y-- gap
    cfg line_force 0
    jmp loop
s17:
    set y, 7                        ; the preamble: 64 bits of 0101..., 8 x 16 slots
    set x, 0x2222
pre:
    mov osr, x
    out line, 16
    jmp y-- pre
.wrap
