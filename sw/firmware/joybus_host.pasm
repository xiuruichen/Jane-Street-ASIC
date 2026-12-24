; Instructions : 88
; Engines/pins : 1 engine. DQ = P0 (uio[0]), open drain: SET PINDIRS 1 = pull low, 0 = release
;                (pin value stays 0, external pull-up gives the high level). in_base = 0.
; Timing       : tick = 1/6 us (div=10 at 60 MHz). Bit = 24 ticks = 4 us.
;                Zero: low 18 ticks (3 us), high 6 ticks (1 us). One: low 6 ticks (1 us), high 18 ticks (3 us).
;                Console stop bit: low 9 ticks (1.5 us), then released. The listen timeout is 200 us.
;                Reply bits: each falling edge re-arms WAIT 0; the bit is sampled 11 ticks (1.83 us)
;                after the edge, then WAIT 1 waits for the rising edge (zero bit) before the next bit.
; Oracle       : test_fw_joybus.py: a Python Joybus controller model and a pin decoder written
;                from the sources below, sharing no code or constants with this file.
; Spec         : N64 Joybus. https://n64brew.dev/wiki/Joybus_Protocol : Zero, One and controller
;                stop bits 4 us, console stop bit 3 us, command 0x01 answered by 4 bytes, the
;                controller stop bit follows the reply. https://github-wiki-see.page/m/ZadenRB/OpenGCC_Firmware/wiki/The-Joybus-Protocol
;                : bit low fractions 75 % (zero) and 25 % (one) of a 4 us bit, console stop bit
;                50 % low, controller stop bit 33 % low, line open collector with pull-up.
;                Bit order within a byte: not stated in the text of either page; MSB first is assumed.
;                Controller response delay: not stated on either page.
;
; Joybus host (console side), one command per frame, single engine.
;
; Host protocol (TX FIFO words, byte in bits 31:24):
;     word 1 = number of reply bytes n, 1..255 (0 is not supported)
;     word 2 = command byte (sent MSB first, then the console stop bit)
;     Each reply byte is pushed as one RX word, bits 7:0 (MSB first). If a reply bit does not
;     start within 200 us, the firmware pushes 0xFFFFFFFF and the frame ends (no controller,
;     or a reply shorter than n). Bytes received before the error are already pushed.
;
; Transmit is unrolled: chains l1_k and l0_k. Block k sends the current bit and extracts the next
; one with OUT Y,1; the next block is chosen by a conditional JMP. Register X holds the reply
; byte counter for the frame; register Y holds the bit stream and then the receive bit counter.

.config {
    set_base=0 set_count=1          ; SET PINDIRS drives P0
    in_base=0                       ; IN PINS and WAIT PIN read P0
    out_shift_right=0 in_shift_right=0
    div=10                          ; 1/6 us per tick
}

; Bit one: low 6 ticks, high 18 ticks. Extracts the next bit in the high phase.
.macro B1 k, nx
l1_\k:
    set pindirs, 1 [5]              ; low 6 ticks (1 us)
    set pindirs, 0 [15]             ; high from here
    out y, 1                        ; next bit
    jmp !y l0_\nx                   ; next bit is zero: go to the zero chain
.endm

; Bit zero: low 18 ticks, high 6 ticks. Extracts the next bit in the low phase.
.macro B0 k, nx
l0_\k:
    set pindirs, 1 [16]             ; low 18 ticks (3 us), out takes the 18th
    out y, 1                        ; next bit
    set pindirs, 0 [4]              ; high 6 ticks (1 us), including the jmp
    jmp y-- l1_\nx                  ; next bit is one (y != 0): go to the one chain
.endm

start:
    set pins, 0
    set pindirs, 0                  ; released, line high
top:
    pull block                      ; word 1: reply length n
    out x, 8                        ; x = n
    sub x, 1                        ; x = n-1: byte counter for the receive loop
    pull block                      ; word 2: command, MSB at bit 31
    out y, 1                        ; bit 7 (MSB) of the command
    jmp !y l0_0
    B1 0, 1
    B1 1, 2
    B1 2, 3
    B1 3, 4
    B1 4, 5
    B1 5, 6
    B1 6, 7
l1_7:                               ; last bit of the command is one
    set pindirs, 1 [5]
    set pindirs, 0 [16]
    jmp stop
    B0 0, 1
    B0 1, 2
    B0 2, 3
    B0 3, 4
    B0 4, 5
    B0 5, 6
    B0 6, 7
l0_7:                               ; last bit of the command is zero
    set pindirs, 1 [17]
    set pindirs, 0 [4]
    jmp stop

; Console stop bit: low 9 ticks (1.5 us), then released. Listen timeout is 1200 ticks = 200 us.
stop:
    set pindirs, 1 [8]
    set pindirs, 0
    setr tmr, 1200
rbyte:                              ; also entered after each received byte
    set y, 7                        ; eight bits per byte
rbit:
    wait 0 pin 0 timeout rfail      ; falling edge of the controller bit (tick T)
    nop [9]                         ; T+1..T+10
    in pins, 1                      ; sample at T+11 = 1.83 us after the edge
    setr tmr, 1200                  ; re-arm for the rising edge and the next bit
    wait 1 pin 0 timeout rfail      ; zero: rising edge at T+18; one: already high
    jmp y-- rbit                    ; 8 bits per byte
    push block                      ; byte, MSB first
    jmp x-- rbyte                   ; next byte: WAIT 0 is re-armed with the line already high
done:
    nop [31]                        ; about 6 us: wait out the controller stop bit before the next frame
    nop [3]
    jmp top
rfail:
    mov isr, ~null                  ; 0xFFFFFFFF = no reply / timeout
    push block
    jmp top
