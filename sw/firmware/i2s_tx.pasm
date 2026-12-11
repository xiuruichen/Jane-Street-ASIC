; I2S transmitter (Philips I2S, 16-bit stereo, MSB first).
;
; Instructions : 12 (of 256)
; Engines/pins : 1 engine. BCLK = P0 (side-set bit 0), WS = P1 (side-set bit 1),
;                SD = P2 (OUT PINS).
; Protocol     : 32 BCLK per frame, WS low = left channel; WS changes one BCLK before
;                the MSB of the next channel, SD changes on the falling BCLK edge and is
;                sampled on the rising edge.
; Host         : one TX word per stereo sample: left << 16 | right.
; Timing       : tick = half BCLK = 18.65625 clks (div = 18 + 168/256). A frame is 67
;                ticks (64 for the 32 data bits per channel plus three setup instructions:
;                PULL and one SET X per channel) = 1250 clks = exactly 48.000 kHz, so
;                BCLK averages 1.608 MHz (33.5 clocks per frame; the extra 1.5 BCLK are
;                part of the idle low phases). Underrun (no word queued) stalls with BCLK
;                high and WS low.
; Oracle       : sigrok-cli i2s (left and right samples). Spec: Philips I2S bus spec.
.side_set 2
.config {
    side_base=0
    out_base=2 out_count=1
    out_shift_right=0
    div=18.65625
}
    mov pindirs, ~null side 1
.wrap_target
    pull block side 1               ; BCLK high, WS low
    set x, 14 side 0                ; left bits 0..14 with WS low
l:
    out pins, 1 side 0
    jmp x-- l side 1
    out pins, 1 side 2              ; left bit 15: WS rises one BCLK before the right MSB
    nop side 3
    set x, 14 side 2
r:
    out pins, 1 side 2
    jmp x-- r side 3
    out pins, 1 side 0              ; right bit 15: WS falls
    nop side 1
.wrap
