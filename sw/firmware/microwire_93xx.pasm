; Microwire master for 93C46-class EEPROMs: shifts out a command, then either shifts data in or polls busy.
;
; Instructions : 35 (of 256)
; Engines/pins : 1 engine. CS = P0 and SK = P1 (SET group, push-pull), DI (to the EEPROM) = P2 (OUT PINS),
;                DO (from the EEPROM) = P8 (in_base and WAIT PIN 0). CS is active high.
; Protocol     : CS high, N command bits MSB first (start bit 1, 2 opcode bits, address, then the data
;                for a write; DI changes while SK is low, the EEPROM samples on the rising edge), then
;                if M > 0 M SK pulses with DO sampled at the end of each high phase (a read: the dummy 0
;                after the last address bit is gone before the first pulse here, so the first bit read
;                is the MSB of the word), CS low. If M = 0: CS low for 2 us, CS high, wait until DO is 1
;                (ready after a write, erase or erase-all; instant for EWEN/EWDS), CS low.
; Host         : two TX words per transaction: w0 = N << 26 | M << 20, w1 = the N command bits left-
;                justified (bit 31 first). RX: M > 0: the word read, right-aligned; M = 0: one status
;                word, 1 = ready, 0 = no ready within 20 ms.
; Timing       : tick = 1 us: command bits SK high 2 us, low 3 us (200 kHz; the 93C46 allows 250 kHz at
;                2.5 V and 1 MHz at 5 V), DI set up 1 us before and held 2 us after the rising edge,
;                read pulses high 3 us / low 4 us (143 kHz), CS low between commands 2 us (minimum 250 ns).
; Oracle       : sigrok-cli microwire stacked with eeprom93xx (address size 6, word size 16) and a 93C46
;                model in the test (self-model written from the data sheet).
; Spec         : Microchip 93C46 / ST M93C46 data sheet (Microwire interface, instruction set).
.config {
    set_base=0 set_count=2
    out_base=2 out_count=1
    in_base=8 jmp_pin=8
    out_shift_right=0 in_shift_right=0
    div=60
}
    set pins, 0
    set pindirs, 3                  ; CS and SK are outputs
    mov osr, ~null
    out pindirs, 1                  ; DI is an output
.wrap_target
    pull block
    out x, 6                        ; N
    out y, 6                        ; M
    pull block                      ; command bits, left-justified
    sub x, 1
    set pins, 1 [1]                 ; CS high, 2 us setup
cmd:
    out pins, 1                     ; DI while SK is low
    set pins, 3 [1]                 ; SK rising edge, high 2 us
    set pins, 1                     ; SK low
    jmp x-- cmd
    jmp !y poll                     ; M = 0: write-type command
    mov isr, null
    sub y, 1
rd:
    set pins, 3 [1]                 ; SK rising edge
    in pins, 1                      ; sample at the end of the 3 us high phase
    set pins, 1 [1]                 ; SK low 2 us
    jmp y-- rd
    set pins, 0 [1]                 ; CS low
    push block
    jmp done
poll:
    set pins, 0 [1]                 ; CS low 2 us
    set pins, 1                     ; CS high: DO shows ready / busy
    setr tmr, 20000
    set x, 1
    wait 1 pin 0 timeout busy
    jmp ready
busy:
    set x, 0
ready:
    set pins, 0 [1]                 ; CS low
    mov isr, x
    push block
done:
    nop
.wrap
