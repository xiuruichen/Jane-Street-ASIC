; I2S transmitter (Philips I2S, 16-bit stereo, MSB first).
;
; Instructions : 12 (of 256)
; Engines/pins : 1 engine. BCLK = P0 (side-set bit 0), WS = P1 (side-set bit 1),
;                SD = P2 (OUT PINS).
; Protocol     : 32 BCLK per frame, WS low = left channel; WS changes one BCLK before
;                the MSB of the next channel, SD changes on the falling BCLK edge and is
;                sampled on the rising edge.
; Host         : one TX word per stereo sample: left << 16 | right.
; Timing       : BCLK = 1.536 MHz (48 kHz x 32): tick = half BCLK = 19.53 clks
;                (div = 19 + 136/256). The two channel-setup instructions
;                stretch the low phase of one BCLK by one tick each, so a frame is 67 ticks and
;                the sample rate is 45.8 kHz (measured 1309 clks per frame), one long BCLK low
;                per channel.
;                Underrun (no word queued) stalls with BCLK high and WS low.
; Oracle       : sigrok-cli i2s (left and right samples). Spec: Philips I2S bus spec.
.side_set 2
.config {
    side_base=0
    out_base=2 out_count=1
    out_shift_right=0
    div=19.53125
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
