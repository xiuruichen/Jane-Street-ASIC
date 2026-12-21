; Dallas / Maxim DS1302 trickle-charge timekeeping chip: three-wire serial host (CE, SCLK, bidirectional I/O).
;
; Instructions : 35 (of 256)
; Engines/pins : 1 engine. CE = P0 (SET PINS bit 0), I/O = P1 (SET PINS bit 1, OUT PINS, IN PINS: out_base = in_base = 1,
;                released with SET PINDIRS for reads), SCLK = P2 (side-set, idles low).
; Protocol     : DS1302 data sheet. CE high starts a transfer. An 8 bit command byte follows, LSB first: bit 7 is 1,
;                bit 6 selects RAM (1) or the clock registers (0), bits 5:1 are the address, bit 0 is read (1) or write
;                (0). Write data goes out LSB first and is latched on rising SCLK edges. For a read the DS1302
;                drives the data bits on falling edges: bit 0 appears after the falling edge that ends the command
;                byte, so the host samples it before the next rising edge. 0xBE/0xBF (clock) and 0xFE/0xFF (RAM) are
;                burst commands that stream bytes until CE falls. CE is held low at least 4 us between transfers.
; Host         : TX word 1 of a transfer: command byte (bits 7:0) and bytes - 1 (bits 10:8, 0 to 7; a clock burst is 8
;                bytes, a RAM burst up to 31 bytes is sent as several transfers by the host). For a write transfer
;                the next TX words each carry one data byte (bits 7:0). A read transfer pushes one RX word (the
;                byte) per byte.
; Timing       : tick = 1 us (div 60 at 60 MHz). SCLK is 500 kHz (1 us low, 1 us high when writing; reads clock
;                with 2 us low and 1 us high), CE rises 4 us before the first SCLK edge and falls 2 us after the
;                last one; CE low time between transfers is at least 4 us. The 2 V timing of the data sheet is met.
; Oracle       : DS1302 pin-level model in the test written from the data sheet (command decode, clock and RAM
;                registers, write protect, burst, read-out on falling edges; flags clock activity with CE low, a
;                host that drives I/O while the DS1302 does, and a timing violation) (self-oracle, no sigrok decoder).
; Spec         : Maxim DS1302 data sheet (19-5152).
.side_set 1
.config {
    side_base=2
    set_base=0 set_count=2
    out_base=1 out_count=1
    in_base=1
    in_shift_right=1 out_shift_right=1
    div=60
}
    set pins, 0 side 0
    set pindirs, 3 side 0
.wrap_target
top:
    pull block side 0
    mov y, osr side 0
    and y, 1 side 0
    mov isr, y side 0               ; 1 = read transfer
    set pindirs, 3 side 0
    set pins, 1 side 0 [3]          ; CE high, 4 us before the first clock
    set y, 7 side 0
cmd:
    out pins, 1 side 0
    jmp y-- cmd side 1
    out x, 3 side 1                 ; bytes - 1
    mov y, isr side 1
    jmp !y wrb side 1               ; 0: write transfer
    jmp rdb side 1
wrb:
    pull block side 1               ; one data byte per word
    set y, 7 side 1
wbit:
    out pins, 1 side 0
    jmp y-- wbit side 1
    jmp x-- wrb side 1
    jmp finish side 1

rdb:
    set pindirs, 1 side 1           ; release I/O (CE stays an output)
rnext:
    mov isr, null side 1
    set y, 7 side 1
rbit:
    nop side 0 [1]                  ; falling edge: the DS1302 puts the next bit on I/O
    in pins, 1 side 0
    jmp y-- rbit1 side 1
    jmp rdone side 1
rbit1:
    jmp rbit side 1
rdone:
    in null, 24 side 1
    push block side 1
    jmp x-- rnext side 1
finish:
    nop side 0 [1]                  ; 2 us after the last clock edge
    set pins, 0 side 0 [7]          ; CE low, at least 4 us (data sheet)
    jmp top side 0
.wrap
