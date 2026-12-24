# Judge notes: st7735 (judge only)

Decoder-only case: none constructed. The raw checks (SCL alternation, CSS/CSH/CHW/SCYC, D/CX and SDA stable on rising SCL) run before the sigrok readback and catch every byte error the decoder could report.

## Sources
- ST7735S v1.1 (2011-11-21). Figure 7 (p.36, rendered and read): TCSH is measured from the last SCL RISING edge to CSX rising. Table 7: TCSS 45 ns, TCSH 45 ns, TCHW 40 ns, TSCYCW 66 ns, TSHW/TSLW 15 ns, TDCS/TDCH 10 ns, TSDS/TSDH 10 ns. Page 35 (3-line table, TCSS/TCSH 15 ns) is NOT this bus: not used.
- Judge CSH check: rise - last SCL rising edge >= 3 clocks (matches figure 7).
- Table 7 limits in the judge and their sheet rows: CSS 3 clocks (TCSS 45 ns, sheet Timing line 1); CSH 3 clocks (TCSH 45 ns, line 2); CHW 3 clocks (TCHW 40 ns, line 3); SCYC 4 clocks (TSCYCW 66 ns, sheet Rate); SCL high/low at least 1 clock each (TSHW/TSLW 15 ns, sheet Rate; implied by the alternating-level check). The 10 ns SDA/D-CX set-up and hold (TDCS/TDCH/TSDS/TSDH) is enforced as no change on the SCL rising clock, which is weaker than 10 ns (one clock = 16.7 ns, so a change in the clock before the rise meets it).
- MAX_CLKS 9 M: choice of this round, bench run cap (sheet "Run" states it).
- TAIL 2000: choice of this round, clocks the harness runs after the last transact returns. Sheet "Run" states it; the last transfer's CSX-high end is checked.
- SLPOUT (0x11): 120 ms wait before the next command. Basis: datasheet 10.1.12 SLPOUT restriction (text layer lines ~5190-5201): "When IC is in Sleep In mode, it is necessary to wait 120msec before sending next command", and the same 120 ms applies in Sleep Out or Display On mode. The judge applies 120 ms after every SLPOUT, which covers both cases. The 5 ms figure in the datasheet (line ~4270, "after releasing RESX") is for the reset sequence, not for SLPOUT, and is not used here.
- Copy: https://cdn.sparkfun.com/assets/9/0/2/5/8/ST7735S_v1.1.pdf (ST7735S v1.1). The PDF is kept in ~/blind-refs/st7735-ref/ (third-party file, not committed).

## Choices
- Chip is the controller, writes only. The decoder's read path (MISO) is not used.
- Spec waveform: SCL period 16 clocks (8 high, 8 low).
- Judge minimum SCL cycle: 4 clocks (66 ns).
- Transactions: SLPOUT, COLMOD (random of 0x03/0x05/0x06), MADCTL (random byte), CASET (random 4 bytes), DISPON.
- SLPOUT gap: 7.2 M clocks minimum. Run about 7.3 M clocks, under MAX_CLKS 9 M and the 12 M hard cap.
- D/CX and SDA legality is checked only against changes on the SCL rising edge within a transfer. A change on the SCL falling edge is legal.
- Sigrok st7735 decoder: it samples D/CX on the SCL falling edge that completes a byte, so a legal change at the falling edge misclassifies bytes. check therefore decodes a latched view (D/CX held from the last rising SCL edge), which is the level the display samples. This is a decoder quirk, not a chip fault.

## Selftest (run_one.sh st7735)
- spec waveform: accepted
- legal, D/CX changes with the SCL falling edge: accepted
- payload bit flipped (CASET byte 2, bit 3): rejected, data bytes mismatch
- missing transaction (MADCTL not sent): rejected, transfer count 4 vs 5
- CSX to first SCL edge 2 clocks (33 ns): rejected, 45 ns setup
- SLPOUT followed by 117 ms (6.9 M clocks): rejected, 120 ms wait
- CSX high 2 clocks after the last SCL rising edge (33 ns): rejected, 45 ns hold (figure 7 reference)
- SDA undriven after setup(): rejected, not driven
- legal, every timing at the judge minimum (CSS 3, SCYC 4 with SCL half period 2, CSH 3, CHW 3): accepted through full check() including sigrok (added this round, it is the extreme run)
- result: selftest passed (3 accepted, 6 rejected)

## Extremes (this round)
- Min timing case is the extreme run above: CSX-to-SCL 3 clocks, SCL high 2 and low 2 (cycle 4 clocks = SCYC), last SCL high 2 then CSX high after 1 low clock (CSH 3), CSX high 3 clocks between transfers (CHW 3).
- Max timing: no max exists for CSS/CSH/CHW/SCYC; the only upper limits are the SLPOUT 120 ms wait and the run cap.
- The min case uses a 3-clock CSX-high gap between transfers (wave gap 3 when min_timing; 8 otherwise). SLPOUT keeps its 120 ms wait.

## Feasibility on the chip
- Engine minimum instruction 1 clock at 60 MHz: SCL and CSX timings are at least 3 clocks, so a bit-engine can meet them.
- Inputs pass a 2-flop synchronizer; the chip is the master here, so no input timing applies.
- Run length 7.3 M clocks is dominated by the 120 ms SLPOUT wait; the engine needs a delay loop of about 7.2 M clocks, which fits 256 instructions with a nested counter.
- Real Bench run time not measured (selftest uses FakeBench).
