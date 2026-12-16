; DMX512 receiver: break detection, start code and slots to the host.
;
; Instructions : 20 (of 256)
; Engines/pins : 1 engine. DMX data in = P8 (ui_in[0]), idle high, NRZ.
; Protocol     : 250 kbaud, frame = start (0) + 8 data LSB first + 2 stop bits. A packet is BREAK (low for
;                at least 88 us as a receiver must accept) + MAB (high) + start code + up to 512 slots, then
;                the next break (or any idle mark time).
; Method       : the first low level after idle is timed with a TMR timeout; a low that lasts 88 us is a break,
;                a shorter one is ignored. Data slots are sampled in the middle of each bit (4 ticks per bit, first
;                sample 5 to 6 ticks after the start edge). A frame whose stop bit reads low is a
;                framing error: it is the beginning of the next break (the packet ended), so the remaining time of the
;                break is timed from there and the receiver resynchronises.
; Host         : RX words: 0x100 when a break has been recognised, then one word per slot (the byte, 0..255), start
;                code first. A packet therefore reads 0x100, start code, slot 1, slot 2, ...
; Timing       : tick = 1 us (div 60 at 60 MHz); bit time 4 us; break threshold 88 us (the timer is loaded 2 ticks after the falling edge, so BREAK_T 85 accepts a break of 88 us).
; Oracle       : sigrok-cli dmx512 decodes the stimulus (break, MAB, start code, channel data); the firmware words
;                must equal what sigrok decodes. Spec: ANSI E1.11-2008 (DMX512-A) receiver minimum break 88 us.
.define FCLK 60000000
.define BREAK_T 85                  ; ticks (us) of low that make a break
.define BREAK_REST 46               ; the break time left after a frame whose stop bit read low

.config {
    in_base=8 jmp_pin=8
    in_shift_right=1
    baud=250000 fclk=FCLK ticks_per_bit=4
}
.wrap_target
hunt:
    wait 1 pin 0                    ; idle
    wait 0 pin 0                    ; a low starts: break or noise
    setr tmr, BREAK_T
    wait 1 pin 0 timeout brk        ; still low after BREAK_T ticks: a break
    jmp hunt                        ; short low: ignore
brk:
    wait 1 pin 0                    ; the break ends, mark after break follows
    set x, 256
    mov isr, x
    push block                      ; 0x100: break seen
slot:
    wait 0 pin 0                    ; start bit
    set x, 7 [3]                    ; the first sample is in the middle of data bit 0
bit:
    in pins, 1 [2]                  ; 4 ticks per bit
    jmp x-- bit
    in null, 24
    jmp pin good                    ; stop bit high (about tick 40): a slot
    setr tmr, BREAK_REST            ; stop bit low: the break has begun, no slot
    wait 1 pin 0 timeout brk
    jmp hunt
good:
    push block
    jmp slot
.wrap
