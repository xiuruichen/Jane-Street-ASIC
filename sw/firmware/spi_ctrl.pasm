; Instructions : 22 (of 256)
; Engines/pins : 1 engine. SCK = P0, MOSI = P1, CS = P2, MISO = P8.
; Timing       : SCK = f_clk / (2 * HALF * TICK); TICK >= 2 (divider-2 safe), so clk/6 to 100 kHz.
; Oracle       : Python SPI target model plus sigrok-cli spi, 5 configurations (test_fw_spi.py).
; Spec         : Motorola SPI (modes 0-3)
;
; SPI controller (master), modes 0-3, MSB- or LSB-first, any frame length.
;
; Protocol : CS low, FRAME clocks, CS high; one TX word in, one RX word out
;            per frame (right-aligned in both directions).
; Pins     : SCK = P0 (side-set, side_base=0), MOSI = P1 (OUT PINS),
;            CS = P2 (SET PINS), MISO = P8 (in_base=8, ui_in[0]).
;            SET PINS spans P1..P2, so one SET also parks MOSI low at idle.
; Config   : .define FRAME (1-32), CPOL, CPHA, LSB (bit order), HALF (ticks per
;            half SCK period, 2..32) and TICK (clks per tick, the divider).
;            SCK = f_clk / (2 * HALF * TICK). TICK defaults to 2 because a divider of
;            1 is not available if the pipelined-fetch clock fallback is taken (ISA
;            divider minimum 2). The source works unchanged at TICK 1 (clk/4 at
;            HALF=2) and is exact at any TICK >= 1.
;            HALF=1 is a fast mode for TICK >= 2: the bit loop is 3 instructions, so
;            a bit takes 3 ticks (SCK high 2 ticks in the A half, 1 tick in the B
;            half: duty 2:1) and SCK = f_clk / (3 * TICK): clk/6 at TICK=2.
;            Max SCK at 60 MHz: TICK 2 HALF 2 = 7.5 MHz, HALF 1 = 10 MHz (was 15 MHz
;            at TICK 1 HALF 2).
;            Mode: SA = CPOL xor CPHA is the SCK level of the "A" half (data
;            launch), SB = not SA the "B" half (sample); idle level = CPOL.
; Cycles   : one bit = 2*HALF ticks. The bit loop is 3 instructions (IN, OUT,
;            JMP x--) with delays, so the loop count costs no extra tick.
; Sampling : MISO is sampled at the START of the next A half, one SCK period
;            after the target launched it. The chip input path costs 3 clks
;            (2 sync flops + output register), so sampling at the B edge would
;            read the previous bit at clk/4. Late sampling works at every rate.
; Cost     : 22 instructions. Limits: one frame per CS assertion; the host
;            pushes right-aligned words (a word must be < 2**FRAME).
; Wrap     : .wrap closes the frame loop (PUSH -> PULL) at zero cost.
.define FRAME 8
.define CPOL 0
.define CPHA 0
.define LSB 0
.define HALF 2
.define TICK 2
.define OUTD ((HALF - 1) - (HALF + 30) / 32)   ; max(HALF - 2, 0) for HALF 1..32
.define SA (CPOL ^ CPHA)
.define SB (1 - SA)
.define PAD_OUT ((1 - LSB) * (32 - FRAME))   ; MSB-first: left-align the TX word
.define PAD_IN (LSB * (32 - FRAME))          ; LSB-first: right-align the RX word

.side_set 1
.config {
    side_base=0
    out_base=1 out_count=1
    set_base=1 set_count=2
    in_base=8
    div=TICK
    in_shift_right=LSB out_shift_right=LSB
}
    set pins, 2 side CPOL           ; CS high (P2), MOSI low (P1)
    set pindirs, 3 side CPOL        ; drive MOSI and CS (SCK: side-set drives it)
.wrap_target
    pull block side CPOL            ; OSR = right-aligned TX word
    set y, PAD_OUT side CPOL
    jmp !y o_done side CPOL
    sub y, 1 side CPOL
o_loop:
    out null, 1 side CPOL           ; shift the word up (OSR << 1)
    jmp y-- o_loop side CPOL
o_done:
    set x, FRAME - 1 side CPOL
    set pins, 0 side CPOL [4]       ; CS low, then setup time
    jmp L_out side SA               ; first A edge
L_in:
    in pins, 1 side SA              ; late sample of the previous bit
L_out:
    out pins, 1 side SA [OUTD]      ; launch the next bit
    jmp x-- L_in side SB [HALF - 1] ; B edge; counts the bits
    in pins, 1 side CPOL [HALF - 1] ; last bit; SCK back to idle
    set pins, 2 side CPOL           ; CS high
    set y, PAD_IN side CPOL
    jmp !y i_done side CPOL
    sub y, 1 side CPOL
i_loop:
    in null, 1 side CPOL            ; shift the word down (ISR >> 1)
    jmp y-- i_loop side CPOL
i_done:
    push block side CPOL
.wrap
