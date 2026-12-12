; Instructions : 13 (of 256)
; Engines/pins : 1 engine. MOSI = P8, SCK = P9, CS = P10, MISO = P13.
; Timing       : master SCK up to clk/12 at divider 2 (the default, divider-2 safe), clk/8 at divider 1.
; Oracle       : Python SPI master model plus sigrok-cli spi (test_fw_spi_target.py).
; Spec         : Motorola SPI (modes 0 and 3)
;
; SPI target (slave), modes 0 and 3, MSB- or LSB-first, any frame length.
;
; Protocol : CS low, FRAME clocks driven by an external master, CS high. One
;            received word is pushed per frame; the reply word is pulled
;            from the TX FIFO right after the previous frame (zeros if the
;            host has not queued one). Modes 0 and 3 differ only in the idle
;            SCK level: both launch MISO on the falling edge and sample MOSI
;            on the rising edge, so the same code serves both (mode 0
;            launches bit 0 as soon as CS falls, because SCK is already low;
;            mode 3 waits for the first falling edge).
; Pins     : MOSI = P8 (in_base, ui_in[0], "pin 0"), SCK = P9 ("pin 1"),
;            CS = P10 ("pin 2", ui_in[2]), MISO = P13 (uo_out[3], OUT PINS).
; Config   : .define FRAME (1-32), LSB and DIV (clks per instruction, default 2). A
;            divider of 1 is not available if the pipelined-fetch clock fallback
;            is taken (ISA divider minimum 2), so the default is 2; the same
;            source works at DIV 1 and only the speed limits below change.
; Host alignment (no alignment code on the engine): the shifts are fixed by
;            the config, so the host adjusts the words.
;              MSB first (shift left): TX word = reply << (32 - FRAME)
;                                      (left-aligned); RX word arrives
;                                      right-aligned, as sent.
;              LSB first (shift right): TX word = reply as is; the RX word
;                                      arrives in the top FRAME bits, host
;                                      does rx >> (32 - FRAME).
;            For FRAME = 32 both are the identity.
; Speed    : master SCK up to clk/12 (half period >= 6 clks) at DIV 2, clk/8 (half
;            period >= 4) at DIV 1; the figures below are for DIV 1. At DIV 2 the
;            same path takes one tick (2 clks) per instruction: WAIT completes
;            within 2 + 2 clks of the edge and the OUT one tick later, so MISO
;            reaches the pin 6 clks after the edge, the setup the master needs
;            before its next rising edge (half period >= 6). The spacing limits
;            below grow by the same tick (measured at DIV 2: CS spacing 12 clks in
;            mode 0, 10 in mode 3; CS low to first edge 8 clks in mode 0). A falling edge reaches the engine 2 clks
;            after the master drives it (2 sync flops), WAIT completes on that
;            clk and the OUT one clk later, so MISO is on the pin 3 clks after
;            the edge (output register included): a master that samples at its
;            next rising edge (4 clks later at clk/8) has one clk to spare. The
;            limit is the 5-instruction bit loop (wait, out, wait, in, jmp) plus
;            the sync flops: a half period under 4 clks samples the previous bit.
; Spacing  : the next CS fall must come >= 4 clks after the last rising SCK
;            edge of the previous frame (2 sync clks, the WAIT, IN, JMP, PUSH
;            and then the engine must have seen CS high once, which needs the
;            high level for >= 1 clk); CS low to the first SCK edge >= 5 clks
;            (mode 0: the first MISO bit must be out before it). Both limits
;            are pinned by boundary tests in test_fw_spi_target.py.
; Abort    : CS raised in the middle of a frame is NOT detected (no instruction
;            can watch CS and SCK at once without halving the speed, so
;            jmp_pin is not used). The engine is then mid-frame: the next frame
;            completes the word (garbled, pushed once) and the frame after
;            that is exact again, because the end of each frame re-arms on CS
;            high. One abort therefore costs that frame and the following one.
; Cost     : 13 instructions. The bit loop is wait / out / wait / in / jmp.
.define FRAME 8
.define LSB 0
.define DIV 2

.config {
    in_base=8
    out_base=13 out_count=1
    set_base=13 set_count=1
    div=DIV
    in_shift_right=LSB out_shift_right=LSB
}
    set pins, 0
    set pindirs, 1                  ; drive MISO
.wrap_target
    mov x, null                     ; empty FIFO: PULL NOBLOCK loads X = 0 as the reply
    pull noblock                    ; next reply word, fetched while CS is still high
    set x, FRAME - 1
    wait 0 pin 2                    ; CS asserted
bit:
    wait 0 pin 1                    ; SCK low: mode 0 passes at once, mode 3 waits
    out pins, 1                     ; launch the next MISO bit
    wait 1 pin 1                    ; rising edge
    in pins, 1                      ; sample MOSI
    jmp x-- bit
    push block
    wait 1 pin 2                    ; CS released
.wrap
