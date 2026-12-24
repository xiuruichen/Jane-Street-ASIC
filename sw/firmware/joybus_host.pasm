; Joybus host (the console side of an N64 or GameCube controller port): sends a command of one or more
; bytes and receives the reply.
;
; Instructions : 36 (of 256)
; Engines/pins : 1 engine. P0 = data line, open drain: the pin is driven low or released, never driven
;                high. It needs a pull-up to 3.3 V.
; Protocol     : 4 us per bit, most significant bit first. Zero = low 3 us, high 1 us. One = low 1 us,
;                high 3 us. The console ends its command with a stop bit: low 1 us, high 2 us.
;                The controller ends its reply with a stop bit of 4 us: low 2 us, high 2 us.
; Host         : words for one frame: number of command bytes c, then c words with the byte in bits 31:24,
;                then the number of reply bytes n. Both numbers are at least 1. All words of a command must
;                be queued before it starts: a late word stretches a bit.
;                Result: n words, byte in bits 7:0. 0xFFFFFFFF = no edge for 200 us: no controller, a reply
;                shorter than n, or no stop bit. It follows the bytes that did arrive.
;                Reply length, CRC (N64 accessories) and meaning of the bytes are the host's work.
; Timing       : tick = 1/6 us (10 clk), 24 ticks per bit, no gap between bytes. Each reply bit is timed from
;                its own falling edge and sampled 2 us later, so the controller's bit rate may differ.
;                At least 3 us pass between the controller's stop bit and the next command.
; Sources      : there is no public specification. Descriptions of working systems, all read:
;                n64brew.dev/wiki/Joybus_Protocol: bit and stop bit lengths, commands with argument bytes,
;                reply within about 62.5 us.
;                OpenGCC wiki, The-Joybus-Protocol: low times of the bits. Its two sentences on stop bits
;                disagree; low 1 us (console) and 2 us (controller) fit both lengths above.
;                joybus-pio (github.com/JonnyHaystack/joybus-pio): MSB first, console stop bit low 1 us, bits
;                sampled at 2 us, GameCube poll = 0x40, 0x03, rumble with an 8-byte reply.
; Oracle       : sw/tests/test_fw_joybus.py, a controller model and a pin decoder in Python. Not tested
;                with a real controller.

.config {
    set_base=0 set_count=1
    out_base=0 out_count=1
    in_base=0
    out_shift_right=0 in_shift_right=0
    div=10
}
.define LISTEN_T 1200               ; 200 us

    set pins, 0                     ; the pin is only ever driven low
    set pindirs, 0
.wrap_target
    pull block                      ; number of command bytes
    mov x, osr
    sub x, 1
next_byte:
    pull block
    mov osr, ~osr                   ; a zero drives the line, a one releases it
    set y, 7
tx_bit:
    set pindirs, 1 [5]              ; ticks 0-5: low
    out pindirs, 1 [11]             ; ticks 6-17: low for a zero, released for a one
    set pindirs, 0                  ; tick 18: high
    jmp y-- same_byte              ; tick 19
    jmp x-- next_byte              ; tick 20; loading the next byte takes ticks 21-23
    nop [2]
    set pindirs, 1 [5]              ; stop bit: low 1 us
    set pindirs, 0
    setr tmr, LISTEN_T
    pull block                      ; number of reply bytes
    mov x, osr
    sub x, 1
rx_byte:
    set y, 7
rx_bit:
    wait 0 pin 0 timeout rx_fail    ; start of a bit
    nop [10]
    in pins, 1                      ; 2 us after the edge
    setr tmr, LISTEN_T
    wait 1 pin 0 timeout rx_fail
    jmp y-- rx_bit
    push block
    jmp x-- rx_byte
    wait 0 pin 0 timeout rx_fail    ; the controller's stop bit
    wait 1 pin 0 timeout rx_fail
gap:
    nop [17]                        ; 3 us
    .wrap
same_byte:
    jmp tx_bit [3]                  ; ticks 20-23
rx_fail:
    mov isr, ~null
    push block
    jmp gap
