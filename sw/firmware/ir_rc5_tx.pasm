; Philips RC-5 transmitter (Manchester coded, 14 bits), line coder.
;
; Instructions : 4 (of 256)
; Engines/pins : 1 engine. Output PIN (default P14), active-high "IR on".
; Protocol     : 14 bits, MSB first: S1 S2 T A4..A0 C5..C0. A bit is two 889 us
;                halves; 1 = off then on, 0 = on then off (the coder's default
;                Manchester: 1 = low to high). Frame 24.9 ms. (Standard RC-5 has
;                S2 = 1; extended RC-5 uses S2 = ~C6, which the host may set.)
; Config       : the TX coder (Manchester, idle low) emits 2 slots per bit, so one
;                tick = 889 us (div = fclk / 1125 = 53333.3). No carrier is
;                generated (demodulated receiver level).
; Host         : one TX word per frame, the 14 frame bits right-aligned.
; Timing       : bit period 1.778 ms +-0.01 %; gaps between frames are set by the
;                host (>= 114 ms by spec for repeats, not enforced).
; Oracle       : sigrok-cli ir_rc5 (active-high). Spec: Philips RC-5 (SB-Projects).
.define PIN 14
.define FCLK 60000000

.config {
    out_base=PIN out_count=1
    out_shift_right=0
    baud=1125 fclk=FCLK
}
    cfg coder_tx mode=manch en
.wrap_target
    pull block
    out null, 18                    ; drop the unused top bits, 14 frame bits left
    out line, 14
.wrap
