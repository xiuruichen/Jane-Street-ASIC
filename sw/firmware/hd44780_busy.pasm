; HD44780 character LCD driver, 4-bit bus, with busy-flag polling (write path plus BF read).
;
; Instructions : 126 (of 256)
; Engines/pins : 1 engine. D4..D7 = P0..P3 (OUT PINS for writes, IN PINS for the busy read, released
;                with MOV PINDIRS). E = P4 (side-set). RS = P5, R/W = P6 (SET PINS, two bits).
;                Hardware note: D4..D7 are 5 V outputs on the LCD during a read. Pins are not 5 V
;                tolerant, so a read needs a low-voltage LCD or a level shifter. No VBUS on these pins.
; Protocol     : power-on init by instruction (HD44780U datasheet, "Initializing by Instruction":
;                wait more than 15 ms, 0x3, wait more than 4.1 ms, 0x3, wait more than 100 us, 0x3,
;                0x2 to select 4-bit), then function set 0x28, display off 0x08, clear 0x01,
;                entry mode 0x06, display on 0x0C. Afterwards each host byte is one command or
;                character: the firmware first polls the busy flag (BF = DB7, read as the first
;                4-bit operation, then the second nibble, which carries AC, is read and dropped;
;                HD44780U "Interfacing to the MPU" and Figure 18, 4-bit transfer timing), waits
;                while BF = 1 up to a bounded time, then writes high nibble then low nibble.
; Host         : TX word per byte = RS << 31 | byte << 23 (RS 1 = character data).
;                RX word per byte: 0 = written; 0xFFFFFFFF = BF stayed 1 past the poll limit, byte dropped.
; Timing       : tick = 250 ns (div 15 at 60 MHz). E high 3 ticks = 750 ns, E low 2 ticks = 500 ns,
;                E cycle 1.25 us. RS, R/W and data are set 2 ticks (500 ns) before E rises and held
;                until 2 ticks after E falls. BF is sampled 500 ns after E rises. Datasheet bus timing
;                (HD44780U, two rows): VCC 4.5-5.5 V: tcycE 500 ns, PWEH 230 ns, tAS 40 ns, tDSW 80 ns,
;                tH 10 ns, tDDR max 160 ns. VCC 2.7-4.5 V: tcycE 1000 ns, PWEH 450 ns, tAS 60 ns,
;                tDSW 195 ns, tH 10 ns, tDDR max 360 ns. The timing above meets both rows.
;                Execution: clear and home take 1.52 ms (Table 6, at fosc 270 kHz); other instructions 37 us.
;                The poll limit is 2 ms (BUSY_TICKS = 8000), chosen here, not a datasheet value.
;                Init waits: 20 ms (>15 ms), 4.5 ms (>4.1 ms), 200 us (>100 us), 2 ms after clear.
; Oracle       : self-written HD44780 bus model in the test (timing, nibble pairing, BF, busy, writes
;                while busy), plus sigrok-cli parallel where it applies. Spec: HD44780U datasheet.
.define TICK 15                     ; 250 ns at 60 MHz
.define BUSY_TICKS 8000             ; 2 ms bounded BF poll per byte
.side_set 1
.config {
    side_base=4
    out_base=0 out_count=4
    set_base=5 set_count=2
    in_base=0
    jmp_pin=3                       ; D7 = P3 = busy flag
    out_shift_right=0
    div=TICK
}
.macro tmr_wait n                   ; wait \n ticks with TMR (\n <= 65535)
    setr tmr, \n side 0
\@w:
    jmp tmr_z \@d side 0
    jmp \@w side 0
\@d:
.endm
.macro enib v                       ; constant nibble on D4..D7 with one E pulse (RS = R/W = 0)
    set x, \v side 0
    mov pins, x side 0
    nop side 1 [2]
    nop side 0 [1]
.endm
.macro ebyte v                      ; constant command byte, RS low, then 200 us
    enib (\v >> 4)
    enib (\v & 15)
    tmr_wait 800
.endm
    mov pindirs, ~null side 0       ; D0..D3 outputs (OUT pins only)
    set pindirs, 3 side 0           ; RS, R/W outputs (SET pins only)
    set pins, 0 side 0              ; RS = 0, R/W = 0
    tmr_wait 40000
    tmr_wait 40000                  ; 20 ms power-on
    enib 3
    tmr_wait 18000                  ; 4.5 ms
    enib 3
    tmr_wait 800                    ; 200 us
    enib 3
    tmr_wait 800
    enib 2                          ; switch to 4-bit
    tmr_wait 800
    ebyte 0x28
    ebyte 0x08
    enib 0
    enib 1
    tmr_wait 8000                   ; clear: 2 ms (datasheet 1.52 ms at 270 kHz)
    ebyte 0x06
    ebyte 0x0C
top:
    pull block side 0               ; TX word: RS << 31 | byte << 23
    setr tmr, BUSY_TICKS side 0
poll:
    mov pindirs, null side 0        ; D0..D3 inputs

    set pins, 2 side 0 [1]          ; RS = 0, R/W = 1
    nop side 1 [1]                  ; E rises (first nibble)
    jmp pin bf_hi side 1            ; sample D7 = BF 500 ns after E rise
    set x, 0 side 0 [1]             ; BF = 0
    jmp bf2 side 0
bf_hi:
    set x, 1 side 0 [1]             ; BF = 1
bf2:
    nop side 1 [1]                  ; second nibble (AC), dropped
    nop side 1
    nop side 0 [1]
    jmp x-- busy side 0             ; BF was 1: poll again
    mov pindirs, ~null side 0       ; ready: D pins outputs
    out x, 1 side 0                 ; RS
    jmp !x cmd side 0
    set pins, 1 side 0 [1]          ; RS = 1, R/W = 0
    jmp go side 0
cmd:
    set pins, 0 side 0 [1]          ; RS = 0, R/W = 0
go:
    out pins, 4 side 0              ; high nibble
    nop side 1 [2]
    nop side 0 [1]
    out pins, 4 side 0              ; low nibble
    nop side 1 [2]
    nop side 0 [1]
    mov isr, null side 0
    push block side 0               ; marker 0: written
    jmp top side 0
busy:
    jmp tmr_z timeout side 0
    jmp poll side 0
timeout:
    mov pindirs, ~null side 0
    mov isr, ~null side 0           ; marker 0xFFFFFFFF: BF stuck, byte dropped
    push block side 0
    jmp top side 0
