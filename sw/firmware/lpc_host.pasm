; LPC (Low Pin Count) bus host: I/O read and I/O write cycles to one peripheral, with SYNC wait states.
;
; Instructions : 66 (of 256)
; Engines/pins : 1 engine. LAD[3:0] = P0-P3 (bidirectional), LFRAME# = P4 (driven), LCLK = P5 (side-set).
; Protocol     : LFRAME# low with LAD = 0000 starts a cycle; one nibble per LCLK. Write: START, cycle type 0010, 4 address nibbles
;                (MSN first), 2 data nibbles (LSN first), TAR (1111 driven, then released), SYNC from the peripheral (0101 = short wait
;                until 0000 = ready), TAR. Read: START, type 0000, 4 address nibbles, TAR, SYNC (waits), 2 data nibbles from the
;                peripheral (LSN first), TAR. The peripheral samples LAD on the rising edge of LCLK and so does this firmware.
; Host         : word 0 = 1 for a write, 0 for a read; word 1 = the 16 bit address in bits 31:16; write only: word 2 = the data byte
;                in bits 7:0. A read pushes one RX word (the data byte).
; Timing       : tick = 2 clks (33 ns at 60 MHz); LCLK is low for 2 to 3 ticks and high for 1 tick (10 MHz class, below the 33 MHz of the
;                bus; the protocol has no minimum LCLK). The SYNC loop holds LCLK high for 3 ticks per wait state.
; Oracle       : sigrok-cli lpc decodes the start, cycle type, address, TAR, SYNC and data of read cycles with the bus as seen by the
;                peripheral; a peripheral model in the test logs every write and returns the data of a read.
.define DIV 2

.side_set 1
.config {
    side_base=5
    in_base=0
    out_base=0 out_count=4
    set_base=0 set_count=5
    out_shift_right=0
    in_shift_right=1
    div=DIV
}
    set pins, 0b10000 side 0
    set pindirs, 0b11111 side 0
.wrap_target
    pull block side 0
    out x, 32 side 0                ; x = 1 for a write, 0 for a read
    mov y, x side 0
    add y, x side 0                 ; y = 2 * x: the cycle type nibble 0010 / 0000
    pull block side 0               ; the address in bits 31:16
    set pins, 0b00000 side 0        ; START: LFRAME# low, LAD = 0000
    nop side 1
    set pins, 0b10000 side 0        ; cycle type clock: LFRAME# high again
    mov pins, y side 0
    nop side 1
    out pins, 4 side 0              ; address nibbles, MSN first
    nop side 1
    out pins, 4 side 0
    nop side 1
    out pins, 4 side 0
    nop side 1
    out pins, 4 side 0
    nop side 1
    jmp !x read side 0
    pull block side 0               ; write: the data byte
    out null, 24 side 0
    out x, 4 side 0                 ; x = high nibble
    out y, 4 side 0                 ; y = low nibble
    mov pins, y side 0              ; data, low nibble first
    nop side 1
    mov pins, x side 0
    nop side 1
    set pins, 0b11111 side 0        ; TAR clock 1: drive 1111
    nop side 1
    set pindirs, 0b10000 side 0     ; TAR clock 2: release LAD
    nop side 1
wsync:
    nop side 0
    mov isr, null side 0
    in pins, 4 side 1               ; SYNC sampled on the rising edge
    mov x, isr side 1
    jmp !x wdone side 1             ; 0000 = ready
    jmp wsync side 1                ; anything else (0101) = wait state
wdone:
    nop side 0                      ; TAR after the SYNC: the peripheral drives 1111 and releases
    nop side 1
    nop side 0
    nop side 1
    set pindirs, 0b11111 side 0
.wrap
read:
    set pins, 0b11111 side 0        ; TAR clock 1: drive 1111
    nop side 1
    set pindirs, 0b10000 side 0     ; TAR clock 2: release LAD
    nop side 1
rsync:
    nop side 0
    mov isr, null side 0
    in pins, 4 side 1
    mov x, isr side 1
    jmp !x rdone side 1
    jmp rsync side 1
rdone:
    nop side 0                      ; data, low nibble first, sampled on the rising edge
    in pins, 4 side 1
    nop side 0
    in pins, 4 side 1
    in null, 24 side 1              ; byte in bits 7:0 (ISR shifts right)
    push block side 1
    nop side 0                      ; TAR
    nop side 1
    nop side 0
    nop side 1
    set pindirs, 0b11111 side 0
    jmp 0 side 0
