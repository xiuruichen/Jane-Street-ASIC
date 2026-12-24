# Judge notes: EM4305 (judge only, not for authors)

## Sources
- Primary: EM Microelectronic AN604010 v1.0 "EM4095 communication with EM4205/EM4305". Text copy: ~/blind-refs/specs/em_an604010.txt. Used: reader-to-tag stop field (32 to 100 RF), logic 0 (MOD high 15 RF, low 17 RF), logic 1 (MOD low 32 RF), command "0101" write and "1001" read, address with parity, data D0..D7, P0 ... PC0..PC7 and stop 0 (45 bits), tag response Manchester at RF/32 with OK pattern 0,0,0,0,1,0,1,0 (8 bits).
- Second source (layout and decoder thresholds): sigrok decoder pd.py at /usr/share/libsigrokdecode/decoders/em4305/pd.py. Field positions (zero bits at 9 and 10, parity at 11) and thresholds (options lines 40-50, decode() lines 330-384). Byte assembly checked this round, see disagreements.
- EM4305 datasheet: NOT read. ~/blind-refs/specs/em4305.pdf is not a PDF (it is an HTML page; pypdf fails with "invalid pdf header"). Its timing values (tPP, tWEE) are not used; the judge's gap values are choices, stated in the sheet.

## Decoder vs AN604010 disagreements (checked this round)
1. Data bit order within a byte. AN604010 text (em_an604010.txt, "Send Data with parity bits (D0 to D7, P0, D8 to D15, P1, ...)") and the LSB-first rule for command and address: D0 goes first, so bit 0 of each byte goes first. The judge and sheet follow this (sheet line 24). pd.py get_8_bits() (lines 186-191) shifts left and ORs each bit, so the first bit read becomes the MSB: pd.py assumes MSB first within a byte. Disagreement. AN604010 wins for the wire. Effect: pd.py printed byte values are bit-reversed. The sigrok readback compares wire bits (bit_value), so it does not test this.
2. Byte order across the word. pd.py get_32_bits() (lines 180-183): byte at idx is least significant, first byte on the wire. Matches the sheet (byte 0 = word bits 7 to 0, sent first). Agreement.
3. Command bits: AN604010 gives literal patterns "0101" (write) and "1001" (read), first transmitted first. The AN text also has an "LSB first" sentence for the command; ambiguous, literal patterns taken as authoritative. Sheet line 22 states them as transmit order.

## Timing rule
- Round 2 first draft said "plus or minus 10 percent of the nominal interval". Absolute 10 percent per edge drifts over a 57-bit frame, so the rule was replaced.
- Current rule (sheet line 13): every MOD edge after the first stop field within 4 clocks (67 ns) of its nominal RF-grid position, grid anchored at the measured first-stop fall. Not cumulative. Judge: EDGE_TOL = 4 (matches sheet).
- Stop length is two edges (rise and fall), so its range check allows 2 x EDGE_TOL = 8 clocks at both ends (48 RF minus 8 clocks is accepted). Choice of this round.
- Jitter tests apply to bit edges only. The stop rise and stop fall are exact in the test schedule, because the fall is the grid anchor. A jittered anchor plus a jittered bit edge gives 8 clocks of relative error, which the sheet rule rejects. Recorded as a finding, not a judge change: an author who jitters the stop fall by 4 and the first bit edge by -4 is outside the sheet rule.
- Earlier this round the judge used EDGE_TOL 8 with a "4 + 4" reason; that did not match sheet line 13 (4 clocks). Changed to 4 to match the sheet.
- Extreme tests (exp_jit.py, full check()): bit-edge jitter alternating +4/-4 accepted; same-sign +4 accepted; +5 rejected; +1 and +2 accepted. Selftest: random +-4 (seed 3) accepted; one bit edge 10 clocks late rejected; 5 clocks late rejected.

## Derived view for the sigrok readback
- Readback view (snapped_edges in judge.py): each raw MOD edge inside a frame is moved to the nearest whole-RF position counted from the frame anchor t0 = measured stop fall + 17 RF. Built from the raw trace only, no decoded bits are used. Edges outside frames (stop fall, idle) are kept unchanged. Duplicate times are merged.
- Why whole-RF snap is safe: every nominal edge offset (17 RF, 32 RF cells, 15 RF pulses) is a whole number of RF, and raw checks bound each real edge within 4 clocks of its nominal position, far less than RF/2 = 240 clocks.
- Reason: pd_em4305.py counts one-bit runs as int(length / womax), womax = 32 RF. A run 1 clock short loses a bit. Without snapping, alternating +-1 clock jitter gave 94 bits instead of 126 (exp_jit.py). With snapping, +-1 to +-4 alternating and same-sign jitter read back correctly.
- Earlier version rebuilt the waveform from the decoded bits. That was circular (a judge decode bug would hide itself) and was replaced.
- Carrier view (write_carrier_view): toggles every RF/2 while MOD low, held 0 while MOD high, built from the snapped edges.

## Readback limits (decoder thresholds, measured)
- pd.py line 352: write mode ends when the field stays on longer than nogap = 300 RF with no gap. Measured earlier with exp_em3.py on the legal carrier view: 9 ones in a row failed the readback on 6 of 6 test words (8-one words passed). pick_value draws write values with at most 8 consecutive 1 bits. Choice of this round, stated in the sheet (line 52).
- Trailing 1 of a read frame: the read frame ends with address parity. If that bit is 1 there is no closing gap before the field stays on, and the decoder does not report it. readback_bits() drops it for read frames only (write frames end with stop bit 0).
- Decoder-only case (selftest, last): a write value with 9 ones in a row on legal timing. Raw checks pass; the sigrok readback rejects it ("sigrok readback", measured 109 bits vs 126).
- Earlier attempts (MOD envelope as input, option changes on the raw MOD trace) read zero bits. Superseded by the carrier view. pd.py decode() lines 352 (nogap), 360 (first field stop), 368-369 (zero test), 373-376 (one test and int(length / womax)), 382-384 (zero test on rise).

## Gap rules (what check() enforces)
- check() enforces only the spec minimums: the next command frame must start at least TAG_BUSY (6 ms) after a write frame ends, and at least RESP_DELAY + 53 * 32 RF (1 ms + answer length) after a read frame ends. It does NOT enforce any upper bound on gaps.
- The padded schedule values (GAP_AFTER_WRITE = TAG_BUSY + 40 RF, GAP_AFTER_READ + 48000 clocks) are used only by the spec-waveform schedule in selftest. An author following the sheet exactly, at exactly the minimums, is accepted: selftest cases "exactly 6 ms after write" and "next frame exactly at answer end" pass.

## Limit traceability (every constant in judge.py)
- RF 480 clocks: sheet (125 kHz at 60 MHz).
- STOP_MIN 48 RF, STOP_MAX 100 RF: sheet. AN604010 range is 32 to 100 RF; 48 is the choice of this round. Decoder default first_field_stop is 40 RF; the judge rejects 40 RF on purpose (selftest 4).
- LOW17 17 RF, CELL 32 RF, HALF 16 RF, logic 0 high 15 RF: AN604010 timing (sheet).
- EDGE_TOL 4 clocks: sheet line 13. The stop check uses 2 x EDGE_TOL (two edges).
- FRAME_MIN 40 RF: choice of this round (minimum high pulse that counts as a frame start).
- RESP_DELAY 60000 clocks (1 ms): choice of this round. AN604010 gives tPP but no number. Sheet line 32 states it.
- TAG_BUSY 360000 clocks (6 ms): choice of this round. AN604010 gives tPC+tWEE with no number. Sheet line 37 states it.
- GAP_AFTER_WRITE, GAP_AFTER_READ: schedule padding only (see Gap rules).
- MAX_CLKS 6000000, TAIL 1200000: choice of this round. TAIL covers the last write frame (57 bits x 32 RF = 875520 clocks plus stop) or the last read answer. Sheet line 52 states both.
- WRITE_CMD, READ_CMD, OK: AN604010 literal patterns.
- Data layout (45 bits, byte order, bit order): AN604010 (see disagreements 1 and 2). Address: 4 bits LSB first, two zero bits, parity: AN604010 LSB rule and pd_em4305.py zero-bit and parity positions.

## Selftest (20 cases, rc 0)
1. Spec waveform accepted.
2. Legal 10 ms gap after write accepted.
3. Legal first field stop 100 RF accepted.
4. First field stop 40 RF rejected.
5. Data bit flipped, parity left wrong: rejected (row parity).
6. Data bit flipped, parity recomputed: rejected (value mismatch).
7. Read not sent: rejected (frame count).
8. Read returns value ^ 1: rejected.
9. Start bit 22 RF: rejected (bit timing).
10. Command 1.6 ms after write: rejected (busy).
11. Command 5.9 ms after write: rejected (busy).
12. Command 0.48 ms after read: rejected (answer not ended).
13. MOD undriven after setup: rejected.
14. Every bit edge +-4 clocks alternating: accepted (extreme jitter, sigrok readback on snapped view).
15. Every bit edge +-4 clocks random (seed 3): accepted.
16. One bit edge 10 clocks late: rejected (grid tolerance 4).
17. One bit edge 5 clocks late: rejected (one clock past tolerance).
18. Exactly 6 ms after write: accepted.
19. Next frame exactly at answer end: accepted.
20. Decoder-only: 9 ones in a row, raw checks pass, sigrok readback rejects it.

## Feasibility at 60 MHz
- 125 kHz RF is 480 clocks, integer; every cell and answer timing is an integer number of clocks.
- The 6 ms busy wait is 360000 clocks, which needs 19 bits of counter. A 16-bit counter would need prescaling.
- The tag answer is 53 bits at 32 RF each: 53 x 32 = 1696 RF cycles (about 13.6 ms), plus the 1 ms delay.
- A half bit (RF/32, i.e. 16 RF) is 7680 clocks. The demodulation sampling window is well inside it.
- Edge placement: 4 clocks is 67 ns. The chip's RF grid is exact (480 clocks), so 4 clocks is a tight but workable budget for an edge generated from a counter.

## Seeds
- Rerun this round after EDGE_TOL 4 and the bit-edge-only jitter change: 20/20 seeds pass (seeds_em4305.log).

## Doubts
- TAG_BUSY, RESP_DELAY, EDGE_TOL, FRAME_MIN and STOP_MIN choices are not from a datasheet; another tag model may need other values. The sheet states the values the author must build to.
- Byte order: the sheet follows AN604010 (D0 first). pd.py assumes MSB first per byte. The judge cannot check the decoded byte values because the decoder output is bit-reversed per byte; only the wire bits are checked. Datasheet not available to confirm.
- Snapped readback view: it tests the judge model with the decoder, not the chip's exact edges (those are covered by the raw checks).
- Stop-length tolerance (2 x EDGE_TOL) and the stop-fall anchor: a tag with a 4-clock stop-fall error and 4-clock bit errors in the opposite direction is outside the sheet rule and is rejected. Consistent with the sheet, but tight for an author.

## Second source
- Proxmark3 armsrc/lfops.c (Prepare_Data, EM4xWriteWord): low byte first, LSB first, even row parity, 8 column parity bits, stop 0, write command 0,1,0,1. Agrees with the frame in the sheet.
