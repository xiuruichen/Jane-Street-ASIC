; HUB75 monochrome row shifter (1/16 scan, 64x32): data, row address, CLK, LAT, OE on the output pins.
;
; Instructions : 5 (of 256)
; Engines/pins : 1 engine. Pins used (output-capable only: P0-P7 are bidirectional, P8-P12 are
;                input-only on this chip, P13-P15 are outputs, so P8-P12 cannot drive a panel):
;                P0     : R1 (pixel data, upper half)
;                P1     : R2 (pixel data, lower half)
;                P2-P5  : A B C D (row address, 1/16 scan)
;                P6     : CLK (rising edge shifts a pixel into the panel)
;                P7     : LAT (latch the shift register into the row)
;                P13    : OE (output enable, 1 = blanked)
;                The G and B channels are not driven (monochrome panel). Full RGB would need 14 pins
;                (6 data, 5 address, CLK, LAT, OE): not possible on the 11 output pins of this chip.
; Protocol     : HUB75 (common practice; no formal standard). The panel samples the data pins and the
;                address on the rising edge of CLK. Pin roles are from general HUB75 usage, not from a
;                panel datasheet read in this session.
; Host         : one TX word per half clock, word = pin image: bit 0 R1, bit 1 R2, bits 2-5 A-D,
;                bit 6 CLK, bit 7 LAT, bit 13 OE (other bits must be 0). Each pixel is two words with
;                the same data and CLK 0 then CLK 1. The row latch is two words with LAT set and CLK 0.
;                The engine does no sequencing of its own: it holds each word on the pins for four clk.
; Timing       : div = 1 (one tick = one clk, 60 MHz). The loop is 4 instructions = 4 ticks, each word
;                is held 4 clk: CLK high 4 clk, low 4 clk, a pixel is 8 clk, 7.5 MHz pixel clock.
; Oracle       : sw/tests/test_fw_hub75.py, decoder on the pin waveforms (edges and widths only).
; Spec         : none read (see Protocol). A real panel may need a lower pixel clock than 15 MHz.
.define DIV 1
.config {
    out_base=0 out_count=14     ; MOV PINS drives P0-P13; bits 8-12 are 0 in every host word
    div=DIV
}
    mov pindirs, ~null          ; all pins output (P8-P12 are input-only on the chip)
.wrap_target
    pull block                  ; word A: data + address, CLK 0
    mov pins, osr
    pull block                  ; word B: same, CLK 1
    mov pins, osr
.wrap
