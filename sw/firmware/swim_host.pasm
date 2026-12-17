; STM8 SWIM (Single Wire Interface Module) host, low-speed mode: entry sequence, sync frame, command frames,
; byte write frames and byte read frames. One open-drain wire.
;
; Instructions : 125 (of 256)
; Engines/pins : 1 engine. SWIM = P0, open drain through SET PINDIRS (the pin value stays 0), read back with
;                WAIT PIN / JMP PIN / MOV PINS (in_base = jmp_pin = 0). An external pull-up makes the high level.
; Protocol     : STM8 SWIM, UM0470. The SWIM clock is HSI/2 = 8 MHz (UM0470 with the 16 MHz HSI), 125 ns. A bit is 22
;                SWIM clocks: a 1 is low for 2 clocks and high for 20, a 0 is low for 20 and high for 2.
;                Enter sequence: the host holds the line low for 16 us, then four pulses at 1 kHz and four at
;                2 kHz; the target answers with a synchronisation frame (low for 128 SWIM clocks = 16 us).
;                A host synchronisation frame is a 128 clock low. A command frame is start 0, three command bits
;                MSB first, even parity, and a target ACK bit; a byte frame is start 0, eight data bits MSB first,
;                even parity, and a target ACK bit. A target byte (read on the fly) is start 1, eight data bits,
;                even parity counted with the start bit, and a host ACK bit (a 1).
; Host         : TX words, kind in bits 31:29. One RX word per word sent, always.
;                0 ENTER           : RX 1 = the target answered with a sync frame, 0 = no answer.
;                1 SYNC            : RX 1.
;                2 COMMAND         : cmd << 21 (bits 23:21, the 3 command bits); RX 1 ACK, 0 NACK, 2 no answer.
;                3 BYTE WRITE      : 3 << 29 | byte << 21; RX 1 ACK, 0 NACK, 2 no answer.
;                4 BYTE READ       : RX byte | parity_error << 8, or 0x200 if the target did not answer.
;                A frame of kind 5 to 7 is dropped without an answer word.
; Timing       : tick = 62.5 ns (div 3.75 at 60 MHz), half a SWIM clock; a bit is 44 ticks (2.75 us). The ACK bit and every
;                target bit is sampled 10 ticks (5 SWIM clocks) after its falling edge: a 1 is already high, a 0
;                is still low. Host bits are exact to the tick (the next bit is chosen and the parity computed
;                in the long phase of the current bit, on three code paths padded to the same length).
; Oracle       : sigrok-cli swim (STM8 SWIM decoder) on the bus trace: enter sequence, commands, byte counts,
;                addresses and data written and read, ACK and NACK; plus a target model in the test.
; Spec         : STMicroelectronics UM0470, STM8 SWIM communication protocol and debug module.
.config {
    set_base=0 set_count=1
    in_base=0 jmp_pin=0
    in_shift_right=0 out_shift_right=0
    pull_thresh=11 push_thresh=10
    div=3.75
}
.define NH1 7997                    ; 1 kHz pulses: high 8000 ticks (500 us)
.define NL1 7996                    ; low 4000 ticks (the loop counter instruction is inside the low)
.define NH2 3997
.define NL2 3996

.macro prep
    jmp !y \@data                   ; y = 0: data bits (or the parity bit) come next
    mov isr, y [1]                  ; y = 2: the parity bit is going out, the next slot is the end of the frame
    jmp \@done
\@data:
    jmp osre \@par
    out isr, 1                      ; next data bit
    jmp \@done
\@par:
    mov isr, x                      ; all data bits sent: the next bit is the parity bit
    set y, 2
\@done:
.endm

    set pins, 0
    set pindirs, 0
.wrap_target
top:
    pull block
    out isr, 3
    jtab kinds, 0, 3
kinds:
    jmp enter
    jmp sync
    jmp cmdf
    jmp bytef
    jmp readf
    jmp top
    jmp top
    jmp top
.wrap

; ---- entry sequence: 16 us low, 4 pulses at 1 kHz, 4 at 2 kHz, then the target's sync frame
enter:
    set pindirs, 1
    set x, 253
e0:
    jmp x-- e0                      ; low 1 + 1 + 254 = 256 ticks = 16 us
    set y, 3
g1:
    set pindirs, 0
    set x, NH1
g1h:
    jmp x-- g1h
    set pindirs, 1
    set x, NL1
g1l:
    jmp x-- g1l
    jmp y-- g1
    set y, 3
g2:
    set pindirs, 0
    set x, NH2
g2h:
    jmp x-- g2h
    set pindirs, 1
    set x, NL2
g2l:
    jmp x-- g2l
    jmp y-- g2
    set pindirs, 0
    set y, 1
    setr tmr, 8000                  ; the target answers within 500 us
    wait 0 pin 0 timeout noresp
    wait 1 pin 0 timeout noresp     ; its sync frame ends
    jmp answer
noresp:
    set y, 0
    jmp answer

; ---- host synchronisation frame: low 128 SWIM clocks = 256 ticks
sync:
    set pindirs, 1
    set x, 253
s0:
    jmp x-- s0                      ; low 1 + 1 + 254 = 256 ticks
    set pindirs, 0
    set y, 1
    nop [31]
    jmp answer

; ---- host to target frames: start 0, data MSB first, parity, then the target's ACK
cmdf:
    out null, 5                     ; only three command bits are sent
bytef:
    set x, 0                        ; x = parity of the data bits (the start bit is 0)
    set y, 0
    mov isr, null                   ; the start bit: a 0
    jmp tail

zero:                               ; T: bit 0 = low 40 ticks, high 4
    set pindirs, 1
    prep                            ; 4 ticks on every path
    nop [31]
    nop [2]
    set pindirs, 0 [1]              ; T + 40
tail:                               ; T + 42
    jtab bits, 0, 2
bits:
    jmp zero
    jmp one
    jmp ack
    jmp ack

one:                                ; T: bit 1 = low 4 ticks, high 40
    set pindirs, 1 [2]
    xor x, 1                        ; parity of the ones
    set pindirs, 0                  ; T + 4
    prep
    nop [31]
    jmp tail                        ; T + 41, the table is entered at T + 42

ack:                                ; the target's ACK bit
    setr tmr, 800
    wait 0 pin 0 timeout noack
    nop [7]
    jmp pin got
    set y, 0                        ; still low after 10 ticks: a 0, NACK
    jmp ackend
got:
    set y, 1
ackend:
    nop [31]
    nop [3]
    jmp answer
noack:
    set y, 2
    jmp answer

; ---- target to host byte: start bit (1), 8 data bits, parity; then the host's ACK
readf:
    set x, 0                        ; parity over the 10 sampled bits: start, 8 data, parity: 0 when even
    mov isr, null
    setr tmr, 8000                  ; the target answers within 1 ms
rbit:
    wait 0 pin 0 timeout rto
    nop [8]
    mov y, pins
    and y, 1
    xor x, y
    in y, 1
    wait 1 pin 0 timeout rto
    setr tmr, 200
    jmp isrf rdone
    jmp rbit
rdone:
    nop [31]                        ; until the parity bit is over
    nop [7]
    mov osr, isr
    out null, 23                    ; 22 zero bits and the start bit
    out y, 8
    mov isr, null
    in x, 1                         ; parity error flag
    in y, 8
    set pindirs, 1 [3]              ; ACK: a 1, low 4 ticks
    set pindirs, 0 [31]
    nop [11]
    push block
    jmp top
rto:
    set y, 512
    jmp answer

answer:
    mov isr, y
    push block
    jmp top
