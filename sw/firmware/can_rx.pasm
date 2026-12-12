; Classical CAN receiver / bus monitor (listen-only, no ACK is driven).
;
; Instructions : 16 (of 256)
; Engines/pins : 1 engine, input only. RXD = P8 (transceiver output, 0 = dominant; in_base and jmp_pin).
; Protocol     : hard-syncs on the SOF falling edge and again on every recessive-to-dominant edge (CAN's own
;                resynchronisation rule). It samples every bit at about 50 % of the bit time (about tick 10
;                of 20) and pushes the raw stuffed bit stream. The end of the frame is found without
;                parsing it: stuffing never allows 6 equal bits inside SOF..CRC, but the 7 EOF bits
;                give 6 recessive bits in a row, so six 1s in a row end the capture.
; Host         : RX words per frame: the raw bits, 32 per word, first bit on the wire in the top bit;
;                then one partial word (the last count mod 32 bits, right-aligned; 0 if there are none);
;                then the number of sampled bits (SOF through the sixth recessive bit). The host
;                destuffs and checks CRC-15 (see test_fw_can_rx.py).
; Timing       : 500 kbit/s, tick = 6 clks (100 ns), 20 ticks per bit. The resync is done in firmware: after a
;                recessive sample, WAIT 0 PIN with a TMR timeout looks for the falling edge; if it comes, the
;                next sample is taken a fixed delay after it, otherwise the bit clock free-runs for one bit.
;                (Hardware CFG RESYNC was tried first: it gives +-8 % with a one-instruction raw sampler, but at one
;                tick per bit there is no instruction left to find the end of the frame, so it cannot gate frames;
;                see docs/protocols.md and test_fw_can_rx.py.) Measured on worst-case
;                stuffed frames: passes at -4 % to +2.5 % bit-clock error (+3 % fails on one frame);
;                the test asserts +-2.5 %, against the +-1.58 % of the CAN 2.0 oscillator budget.
; Oracle       : sigrok-cli can on the bus trace (identifier, DLC, data, CRC sequence) plus an
;                independent CRC-15 and destuffer in the test; planted faults (data bit, stuff
;                violation) are caught there.
; Spec         : ISO 11898-1 classical base and extended frame layout (CAN 2.0).
.config {
    in_base=8 jmp_pin=8
    in_shift_right=0
    autopush=1 push_thresh=32
    baud=500000 ticks_per_bit=20
}
.wrap_target
idle:
    wait 0 pin 0                    ; SOF: the bus goes dominant
    set y, 5
    set x, 0 [4]                    ; first sample about 12 ticks (60 %) after the edge
sample:
    in pins, 1                      ; raw bit into the ISR (autopush at 32)
    add x, 1
    jmp pin high
    set y, 5                        ; dominant bit: restart the recessive run
    jmp sample [15]                 ; 5 + 15 = 20 ticks per bit
high:
    jmp y-- next                    ; recessive bit: run counts down
    push block                      ; sixth recessive bit in a row: the frame is over
    mov isr, x
    push block
.wrap
next:                               ; recessive bit sampled: look for the next recessive-to-dominant edge
    setr tmr, 12
    wait 0 pin 0 timeout late       ; edge expected about 6 ticks after the sample point
    jmp sample [7]                  ; edge seen: hard resync, next sample 14 ticks after it
late:
    jmp sample [1]                  ; no edge (recessive again): keep the bit clock, 20 ticks per bit
