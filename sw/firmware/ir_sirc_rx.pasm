; Sony SIRC receiver (12, 15 and 20 bit frames) on a demodulated (active-low) IR receiver output.
;
; Instructions : 25 (of 256)
; Engines/pins : 1 engine. IR = P8 (ui_in[0]), idle high, burst = low (a TSOP-style demodulator output).
; Protocol     : start burst 2400 us + space 600 us, then 12, 15 or 20 bits LSB first, each a burst of 600 us (0)
;                or 1200 us (1) followed by a space of 600 us. The frame ends when the space after a burst
;                lasts longer than 1800 us.
; Method       : pulse width coding. Every burst is timed with a TMR timeout: still low after about 850 us is a 1.
;                The start burst is told from noise by 1800 us. A space longer than 1800 us ends the frame.
;                The bits shift into the ISR from the top (LSB first), the frame is then padded to the right.
; Host         : two RX words per frame: the bits right-aligned (command | address << 7 for 12 bits), then the
;                number of bits received.
; Timing       : tick = 25 us (div = fclk / 40000), thresholds 72 ticks (1.8 ms) and 32 ticks (0.8 ms, plus 2 ticks of latency).
;                Frame bits shorter or longer than 25 % are still read; a start burst under 1.8 ms is ignored.
; Oracle       : stimulus built in the test from the SB-Projects SIRC timing table; the 12 bit frames are also
;                decoded by the independent pulse-width decoder of test_fw_sirc.py (sigrok has no SIRC decoder).
.define FCLK 60000000

.config {
    in_base=8
    in_shift_right=1
    baud=40000 fclk=FCLK
}
.wrap_target
hunt:
    wait 1 pin 0                    ; idle
    wait 0 pin 0                    ; a burst starts
    setr tmr, 72
    wait 1 pin 0 timeout lead       ; still low after 1.8 ms: a start burst
    jmp hunt                        ; shorter: noise
lead:
    wait 1 pin 0                    ; the start burst ends
    set x, 0                        ; bits received
    set y, 31                       ; counts the bits down for the padding
    mov osr, ~null                  ; a source of ones
space:
    setr tmr, 72
    wait 0 pin 0 timeout done       ; the next burst, or the frame ends after 1.8 ms
    setr tmr, 32
    wait 1 pin 0 timeout one        ; burst longer than about 0.85 ms: a 1
    in null, 1                      ; a 0
    jmp count
one:
    wait 1 pin 0                    ; the rest of the burst
    in osr, 1
count:
    add x, 1
    sub y, 1
    jmp space
done:
    in null, 1                      ; pad the ISR to 32 bits, 32 - bits times
    jmp y-- done
    push block
    mov isr, x
    push block
.wrap
