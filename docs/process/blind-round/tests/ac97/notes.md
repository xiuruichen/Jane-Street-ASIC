# ac97 judge notes (judge only)

## RULING for coordinator: zero-clock output rule (decision at top of report)
- Rule: SYNC and SDATA_OUT must change on the first 60 MHz clock where the BIT_CLK level reads 1, and on no other clock (delay 0 only; 1 clock before, 1 clock after, and any later clock fail).
- Window from the spec: Table 56 (rev 2.3, line 4832) gives tco max 15 ns and no minimum. Table 57 (lines 4837-4838) gives input setup and hold 10 ns about the falling edge. Lines 4856-4858: outputs update on the rising edge, valid before the falling edge.
- Bench: BIT_CLK edges sit on the 60 MHz grid. One clock is 16.7 ns, which is more than 15 ns, so the only clock that meets tco max for every edge position is the first clock reading 1. Output in any later clock is a late edge. Output before the rising edge is outside the spec's update rule (line 4856-4857).
- Consequence: the chip must predict BIT_CLK rising edges (625/128 pattern) and drive the output on the predicted clock. It cannot wait for BIT_CLK on the pin (2-flop sync makes it 2 or more clocks late).
- Alternative if the coordinator rules otherwise: relax to 1 clock (16.7 ns, which exceeds 15 ns, so that would also need a PM decision). Not changed in this round.
- Extremes: no tolerance exists beyond the exact-clock rule, so the spec waveform (exact 256-cycle frame, exact 625/128 BIT_CLK) is the only extreme. Not run separately.

## Round-2 changes (advisor review)
- Codec now drives BIT_CLK onto pin P0 with set_in(BCLK, level). The recorder reads the "bclk" net from the pin (ext_uio bit 0), not from the formula, so a dead P0 is visible.
- lead_in_view: BIT_CLK is the 625/128 formula over the first LEAD clocks, then the recorded pin edges shifted by LEAD (one frame, 1250 clocks, so the pattern repeats).
- Fake chip samples SDIN on falling edges (input bit p changes on R(p+1), sampled at the next falling edge). Read replies are built from those sampled bits (slot 2 bits 19:4 of the input frame after the command), not from the register table. A wrong reply still fails.
- Run end: TAIL 4000 clocks after the last transact returns; the sheet says the last transact waits for its reply.
- Run order: devices run before the recorder logs each clock (harness FakeBench and Bench both do this, harness.py _on_clk), so the zero-clock tco rule compares the same clock.

Sources (all from AC'97 rev 2.3, ~/blind-refs/specs/ac97_r23b.txt; rev 2.2 file present but not used for values):
- Frame: Figure 10 (lines 1290-1342), 256 BIT_CLK per frame, SYNC high 16 BIT_CLK at frame start (line 1396).
- Slot 0 tag: valid bits in the MSBs, codec ID in the LSBs (line 1356). Output slot 0: bit 15 valid frame, bits 14:3 slot-valid tags, bit 2 reserved, bits 1:0 codec ID (lines 1510-1557).
- Slot 1 output: bit 19 R/W, 1 = read (lines 1581-1586); index in bits 18:12. Slot 2 output: data bits 19:4 (positions 36 to 51 in the frame model).
- Input slot 0: bit 15 codec ready (lines 1241, 1663). Input slot 1 status address echo bits 18:12; input slot 2 status data bits 19:4.
- Edge timing: controller transitions SDATA_OUT on the rising edge after SYNC (lines 1518-1522: SYNC is sampled on the falling edge after its rise, and the first bit position of slot 0 is transitioned on the next rising edge). Codec transitions SDATA_IN on the rising edge (line 1672). Section 4.5.3 (about line 1861): read data is in the next input frame.
- Table 56 row "output valid delay from BIT_CLK rising edge, tco max 15 ns" (line 4832). Table 57 rows: input setup to falling edge 10 ns min (line 4837), input hold from falling edge 10 ns min (line 4838). Table 58 rise/fall plus flight 7 ns max (lines 4842-4847). Text at lines 4856-4858: outputs update on the rising edge and are valid before the falling edge; inputs are latched on the falling edge. The table captions are offset from their rows in the text layer: rows were matched by label, not position.
- Clock: 60 MHz / 12.288 MHz = 625/128 clocks per BIT_CLK cycle; one frame = 1250 clocks exactly. BIT_CLK level floor(256c/625) mod 2 (bench choice of phase: level 0 at clock 0).

Choices of this round (not from the spec; listed so they can be questioned):
- MAX_CLKS 1000000 and TAIL 4000: choice of this round. MAX counts from clock 0, so it includes setup() (SPI program load). Sheet "Run" states both.
- Output rule: SYNC and SDATA_OUT change in the first clock where BIT_CLK reads 1, that is delay 0 clocks. Reason: the bench quantizes the edge to the clock grid, so the true edge lies within the clock before the first clock reading 1; a change in that clock is 0 to 16.7 ns after the true edge. Only zero clocks guarantees the 15 ns of Table 56 for any edge position. One clock later (16.7 ns) is rejected. This is stricter than the 15 ns figure needs in the best case.
- Input: codec changes SDATA_IN on the rising clock, about 2.4 clocks (40 ns) before the falling edge, so Table 57 setup (10 ns) and hold (10 ns) hold by construction. The chip's input sampling is not timed separately.
- Read check: transact replies compared to the register model (writes before reads only; no reset values used).
- Transactions: 4 (write a, read a, write b, read b), indices drawn from even addresses 2 to 126 with a different pair per seed.
- Idle frames: 2 extra in the legal variant; frames between transactions are idle (valid frame bit only).
- Codec ready bit always 1 after alignment in the input frame (spec allows this).
- Sample of SYNC/SDATA_OUT starts at the first falling edge with SYNC high. Codec ignores that first sample for data; output bit i is taken from the falling edge that follows R(i+1).

Decoder readback (cross-check only, not author-facing):
- Decoder: pd_ac97.py (sigrok 0.x, ac97 decoder). Frame start: lines 495-497 start a frame on the falling sample after the first SYNC-high sample (SYNC[k-1] high, SYNC[k-2] low, bit 0 = sample k). This is the spec's R0/F0/R1 rule above. The decoder comment at lines 479-481 ("SYNC rises one cycle before the start of a frame") matches the code and the spec. Decoder was right; the judge was wrong at first (see quirks).
- Slot assembly: lines 445-468 take slot bits from frame position prev_len to the slot end, MSB first (bits_to_int, lines 176-182). Slot lengths 16, then 20 each (line 160).
- Readback: slot_texts (judge) vs slot-out-raw and slot-in-raw annotations (decoder), frame by frame, for all complete frames. The view is the lead-in view described below.
- Lead-in view (derived view, readback only): SYNC, SDATA_OUT and SDATA_IN are shifted later by 1250 clocks (one frame, 256 BIT_CLK cycles, so each shifted edge stays on the BIT_CLK grid). BIT_CLK is not shifted and runs across the whole view. Reason: the decoder needs a BIT_CLK falling edge with SYNC low before the first SYNC rise. Shifting BIT_CLK too (first version) left no such edge and the decoder dropped frame 0. The raw checks (rules 1 to 4) use the unshifted trace, so the view changes only what the decoder reads.
- Sigrok runs on VCD with real=True (ns timestamps).

Quirks found while building this judge (the decoder was right each time):
1. First readback mismatch: decoder read slot 0 as "e000" (frame 1) instead of "8000" (frame 0). Cause: the judge's codec and fake chip put output bit 0 on the SYNC rising edge (spec: next rising edge). Fixed in the judge (fake drives bit i on R(i+1); codec samples bit i on F(i+1)). Not a decoder bug.
2. Second mismatch: frame 0 dropped by the decoder. Cause: the lead-in view shifted BIT_CLK too (see the view note). Fixed.
3. The output bit at frame position 255 and the next frame's SYNC rise are on the same rising edge (one clock). Both are legal per the spec timing rule and the judge does not treat it as a conflict; the codec counts 256 samples from F0.

Known limits:
- Read latency: transact may wait for the next frame, reply timing is not checked.
- Output slot 0 bits 2 and 1:0, and reserved bits, are not checked (the frame model sends them as 0 except codec ID 00 and the input codec ready bit).
- Slot 2 data on reads is not checked. Slot 1 valid tags on idle frames are not checked; only command frames are decoded.
- Decoder-only case: none. The readback is the decoder check and runs on the spec waveform in the selftest.

Selftest (scratchpad, rc 0): 10 cases. Accepted: spec waveform, legal variant (other seed, 2 extra idle frames). Rejected: 1 clock late (16.7 ns, rule 1), 1 clock early (delay -1, added this round), 3 clocks late, payload bit flipped, missing transaction, wrong read value (XOR 0x0100), SYNC 255 cycles, SDATA_OUT undriven after setup.

Feasibility on the chip (risk for the author):
- BIT_CLK reaches the chip through input synchronization (about 2 to 3 clocks). A chip that waits to see the BIT_CLK rising edge changes SYNC and SDATA_OUT 2 or more clocks late, which fails the zero-clock rule. The chip must predict BIT_CLK rising edges from the 625/128 pattern (fractional divider with edge resync) and change outputs in the predicted clock. The judge does not dictate the method; it checks the result.
- Why no "late but before next rise" window is accepted: spec lines 1388-1390 and 1523 (serial data transitions on BIT_CLK rising edge, receiver samples on the following falling edge); lines 4856-4858 (controller updates on rising edge, codec latches on falling edge). A change after the falling edge lands in the sample window, so the judge rejects delay 3 (case "after the falling edge"). Only a change on the rising-edge clock is accepted (legal variant case and delay 0).
- Early window (after falling edge + 10 ns hold, before the next rise) is NOT legal. Spec line 4856-4857: the output is updated on the BIT_CLK rising edge, "drives it valid prior to BIT_CLK falling, and holds it valid for the entire duration of BIT_CLK low". Table 56 (line 4832) gives only a max, no minimum delay, so there is no early allowance. The judge keeps the rising-edge-clock rule and the delay-3 rejection. Advisor point 3 checked against this text.
- Feasibility: at 60 MHz a 15 ns tco max is 0.9 clock, so the only legal output change is on the rising-edge clock. A chip that sees BIT_CLK through a 2-flop sync (2 to 3 clocks late) fails this rule. Flagged to the coordinator before hashing.
- The rule is strict. If the zero-clock rule is judged too strict for the spec, the output rule is the one thing to relax (to 1 clock). That is a PM decision, not a judge change this round.
- Instructions: 4.88 clocks per BIT_CLK cycle, 256 instructions per engine: fits SYNC generation and serial shifting in one engine.
- Run cost: 1250 clocks per frame, about 15 frames for 4 transactions plus idle and reads, well under 1000000 clocks.

Doubts:
- The position 255 / next SYNC coincidence (quirk 3) is taken from the spec's R(p+1) rule; the spec text does not state it, so the sheet states the rising-edge rule only.
- Zero-clock output rule is the judge's choice (see choices).
- Whether the author meets the zero-clock rule with input synchronization is the main question; if not, the judge shows a timing failure, which is the sheet's rule.

## What a pass means on a board
- A pass needs BIT_CLK and the chip clock locked at 625/128. A board gets that only from a common clock source. State this next to the result.
