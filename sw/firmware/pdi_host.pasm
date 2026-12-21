; Atmel/Microchip AVR PDI (Program and Debug Interface) host: byte frames out, byte frames in, BREAK and idle clocks.
;
; Instructions : 171 (of 256)
; Engines/pins : 1 engine. PDI_CLK = P0 (side-set, idles high), PDI_DATA = P1 (push-pull, released with SET PINDIRS
;                for the target's reply; read back by IN PINS, JMP PIN and MOV PINS: in_base = jmp_pin = 1).
; Protocol     : ATxmega PDI. Each byte is a frame of 12 bits: start (0), 8 data bits LSB first, even parity,
;                two stop bits (1). The host changes DATA while PDI_CLK is low and the receiver samples it on the
;                rising edge. The same frame carries the target's replies; the bus turns around after the host's
;                last stop bit. A BREAK is 12 low bits (a frame of zeros including both stop bits), followed here by 12 idle bits. The PDI instruction set (LDS,
;                STS, LD, ST, LDCS, STCS, REPEAT, KEY) is left to the host: this firmware is the PDI physical layer.
; Host         : TX words, kind in bits 1:0.
;                0 SEND  : byte << 2. Drives one frame, parity computed here. No RX word.
;                1 RECV  : waits up to 1040 clocks for the target's start bit and reads one frame. RX word: data
;                          bits 7:0, received parity bit 8, stop bits 9 and 10 (both 1 in a good frame), bit 11 set
;                          if the parity over data and parity bit is odd (parity error), 0x1000 = no start bit.
;                2 BREAK : 12 clocks with DATA low, then 12 with DATA high. No RX word.
;                3 IDLE  : (n - 1) << 2: n clocks with DATA high (enable sequence, guard time). No RX word.
; Timing       : tick = 4 clks. A sent bit is 4 ticks (PDI_CLK 3.75 MHz, 2 ticks low and 2 high). While receiving,
;                a bit is 8 ticks (1.875 MHz, 2 low and 6 high: the host samples 2 ticks after the rising edge and
;                counts parity) and the start-bit search runs at 6 ticks per clock (2.5 MHz); PDI is synchronous, so
;                only the minimum clock periods matter. The target changes data after the falling edge. The default
;                guard time of the target is 128 bits, so the search window is 1040 clocks.
; Oracle       : sigrok-cli avr_pdi on CLK and DATA (UART framing with parity and stop checks, KEY, STCS, LDCS, LDS,
;                STS and REPEAT decoded, host and device data) plus a target model in the test that answers the
;                reads from a register file and a memory.
; Spec         : Atmel AVR1612 and the ATxmega A manual, Program and Debug Interface chapter.
.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=1 set_count=1
    in_base=1 jmp_pin=1
    in_shift_right=1 out_shift_right=1
    div=4
}
.define GUARD 1040

.macro sbit v                       ; one fixed bit v: 2 ticks low, 2 ticks high
    set pins, \v side 0
    nop side 0
    nop side 1
    nop side 1
.endm

.macro dbit                         ; one data bit from the OSR, parity accumulated in X
    out y, 1 side 0
    mov pins, y side 0
    xor x, y side 1
    nop side 1
.endm

.macro rbit                         ; read one bit: sampled 2 ticks after the rising edge into the ISR
    nop side 0 [1]
    nop side 1
    nop side 1
    mov y, pins side 1
    and y, 1 side 1
.endm

    set pins, 1 side 1
    set pindirs, 1 side 1
.wrap_target
top:
    pull block side 1
    out isr, 2 side 1
    jtab kinds, 0, 2 side 1
kinds:
    jmp sendb side 1
    jmp recvb side 1
    jmp brk side 1
    jmp idle side 1
.wrap

sendb:
    set pins, 1 side 1
    set pindirs, 1 side 1
    set x, 0 side 1
    sbit 0                          ; start bit
    dbit
    dbit
    dbit
    dbit
    dbit
    dbit
    dbit
    dbit
    mov y, x side 0                 ; even parity
    mov pins, y side 0
    nop side 1
    nop side 1
    sbit 1
    sbit 1
    jmp top side 1

recvb:
    set pindirs, 0 side 1           ; release DATA
    set x, GUARD - 1 side 1
srch:
    nop side 0 [1]
    nop side 1
    nop side 1
    jmp pin quiet side 1            ; DATA still high at the sample point: no start bit yet
    jmp got side 1
quiet:
    jmp x-- srch side 1
    set y, 4096 side 1              ; no start bit: 0x1000
    jmp answer side 1
got:
    set x, 0 side 1
    mov isr, null side 1
    rbit                            ; d0
    xor x, y side 1
    in y, 1 side 1
    rbit
    xor x, y side 1
    in y, 1 side 1
    rbit
    xor x, y side 1
    in y, 1 side 1
    rbit
    xor x, y side 1
    in y, 1 side 1
    rbit
    xor x, y side 1
    in y, 1 side 1
    rbit
    xor x, y side 1
    in y, 1 side 1
    rbit
    xor x, y side 1
    in y, 1 side 1
    rbit                            ; d7
    xor x, y side 1
    in y, 1 side 1
    rbit                            ; parity bit
    xor x, y side 1
    in y, 1 side 1
    rbit                            ; stop 1
    in y, 1 side 1
    rbit                            ; stop 2
    in y, 1 side 1
    in null, 21 side 1              ; 11 bits, d0 at bit 0
    mov y, isr side 1
    jmp !x fine side 1
    or y, 2048 side 1               ; parity error
fine:
answer:
    mov isr, y side 1
    push block side 1
    jmp top side 1

brk:
    set pins, 0 side 1
    set pindirs, 1 side 1
    set x, 11 side 1
bl:
    nop side 0 [1]
    jmp x-- bl side 1 [1]           ; 12 low bits
    set pins, 1 side 1
    set x, 11 side 1
bi:
    nop side 0 [1]
    jmp x-- bi side 1 [1]           ; then 12 idle bits
    jmp top side 1

idle:
    out x, 16 side 1
    set pins, 1 side 1
    set pindirs, 1 side 1
il:
    nop side 0 [1]
    jmp x-- il side 1 [1]
    jmp top side 1
