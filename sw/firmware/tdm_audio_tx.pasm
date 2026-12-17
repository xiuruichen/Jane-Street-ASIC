; TDM audio transmitter: 8 channels of 16 bit in one frame, 48 kHz, MSB first, frame sync one bit early.
;
; Instructions : 6 (of 256)
; Engines/pins : 1 engine. BCLK = P0 (side-set bit 0), FS = P1 (side-set bit 1), SD = P2 (OUT PINS).
; Protocol     : one frame is 8 channel slots of 16 bits. The frame sync FS is high during the last bit of the previous frame,
;                so it leads the first data bit by one bit (the I2S style frame sync used by most TDM codecs). SD changes on the
;                falling BCLK edge and is sampled on the rising edge.
; Host         : four TX words per frame, two channels per word: channel 0 in bits [31:16], channel 1 in bits [15:0], and so
;                on up to channel 7. Preload the ring: an empty ring stops BCLK with the clock high and FS low.
; Config       : autopull of 32 bits, MSB first. Tick = half BCLK; a frame is 257 ticks (256 for the 128 bits plus the one SET that
;                reloads the counter), tick = 1250 / 257 = 4.863 clks (div = 4 + 221/256, the closest 1/256 step), so a frame is
;                1249.9 clks = 48.005 kHz and BCLK is 6.16 MHz.
; Timing       : frame period 1249.9 clks (-0.01 % of 1250); BCLK 50 % duty except one high phase per frame that is one tick longer.
; Oracle       : sigrok-cli tdm_audio (8 channels of 16 bit, rising edge), plus an independent bit-level decoder in the test.
.side_set 2
.config {
    side_base=0
    out_base=2 out_count=1
    out_shift_right=0
    autopull=1 pull_thresh=32
    div=4.86328125
}
    mov pindirs, ~null side 1
.wrap_target
    set x, 126 side 1               ; BCLK high, FS low
l:
    out pins, 1 side 0
    jmp x-- l side 1
    out pins, 1 side 2              ; the last bit of the frame, FS high
    nop side 3
.wrap
