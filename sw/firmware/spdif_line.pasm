; S/PDIF line driver: shifts the half-cells built by spdif_tx.pasm out at 6.144 Mhalf-cells/s.
;
; Instructions : 3 (of 256)
; Engines/pins : engine 1 of the S/PDIF pair, drives P0 through the TX line coder (NRZ).
; Host         : none. TX words arrive from engine 0 (rx_dest = 1): 32 half-cell levels each, first
;                half-cell in bit 31.
; Oracle       : see spdif_tx.pasm (the pair is tested together in test_fw_spdif.py).
; Timing       : tick = one half-cell = 9 + 196/256 clks (6.144 MHz at 60 MHz), so one subframe is two
;                words and a frame is 1250 clks (48 kHz).
.config {
    div=9.765625
    out_base=0 out_count=1
    out_shift_right=0
}
    cfg coder_tx mode=nrz en
.wrap_target
    pull block
    out line, 32
.wrap
