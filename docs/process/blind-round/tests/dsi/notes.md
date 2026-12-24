# Judge notes: dsi (judge only)

## Sources
- Tridonic "DSI Spezifikation" V2.0, 20.07.2001 (German), section 4.2 Frame (p.5) and the forward-channel figures: 1200 baud, one transmission bit 833 us +-10 percent; frame = 1 start bit (logic 1, uncoded) + 1 Manchester data byte + 4 stop bits (logic 0, uncoded) = 21 transmission bits = 17.5 ms; settling time between frames at least 5 ms (spec text: "Die minimale Zeit zwischen zwei Frames (Settling-time) ist 5ms"). Manchester violation and start/stop errors are the spec's error classes. Saved text: ~/blind-refs/specs/dsi_tridonic.txt (third-party copy, not committed).
- Figure 5 (page 5): logic 1 = high then low, logic 0 = low then high. Second source for the bit timing: Lunatone DALI/DSI document (~/blind-refs/specs/dsi2.txt), 1200 baud.
- Frame length: 21 x 50000 = 1.05 M clocks at 60 MHz (17.5 ms).

## Sigrok decoder (pd_dsi.py, /usr/share/libsigrokdecode/decoders/dsi/, Jeremy Swanson 2015)
- Used as a second check in check(): the decoded "Data: XX" annotations (class dsi=raw) must equal the transaction bytes in order.
- Decoder options: dsi=line, polarity=active-high. Active-high reads the spec's Figure 5 polarity: the measured data bytes are correct under it, so no disagreement with the spec.
- Quirk 1 (measured): on the spec waveform with the chip line low from time 0, the decoder drops the first frame (3 frames sent, 2 decoded). With a 10 ms idle-low lead-in before the first frame it decodes all three. Cause: the decoder's frame sync needs an idle period before the first start bit. Not a chip requirement: the sheet does not ask for a lead-in.
- Quirk 2: pd.py documents 9-bit and 17-bit frames. The spec frame is 21 bit times. In practice the decoder reads the 21-bit frames correctly (measured, 3/3 frames, and all selftest accepted cases). Its own frame-length comments disagree with the spec; the spec wins, and the measured result is what the decoder gives on spec frames.
- Derived view (documented, as with st7735): the sigrok check runs on the raw line trace with LEAD = 10 ms of idle low prepended (view only). The raw-trace checks (timing, settling, Manchester, payload, driven) run first on the unmodified trace, so the lead-in cannot hide a chip error.
- Decoder-only case: none constructed. Every raw check that the decoder could also catch (bit timing, Manchester, payload) is caught first by the raw checks; the decoder adds a second readback of the data bytes.

## Limits in judge.py (traceability, D)
- MAX_CLKS 6 M: choice of this round (frames take about 3.75 M clocks plus the tail). Sheet "Run" states it.
- TAIL 1.1 M: choice of this round. Clocks the harness runs after the last transact returns; it covers one full frame (21 x 50000 clocks = 1050000), so an early return does not cut the last frame. Sheet "Run" states it.
- P = 0: pin from sheet.
- HB = 50000 clocks: 1/1200 s at 60 MHz, sheet "Bit timing".
- FRAME = 21: sheet "Frame".
- SETTLE = 5 ms: spec settling time, sheet "Settling time".
- TOL = 0.10: spec tolerance plus or minus 10 percent, sheet "Bit timing". Extremes (exp_ext_dsi.py, full check() with sigrok): every bit +10 percent, every bit -10 percent, and frames alternating +10/-10 are accepted; every bit +11 or -11 percent is rejected. No float epsilon needed at the boundary (the 10 percent limit is an integer clock count at these sizes).
- Settling time is measured from each frame's own end (21 of that frame's measured bit times after its first edge), not from the nominal 21 x 50000. Without this, a legal chip 10 percent fast gets a 195000-clock settling time and is rejected. Fixed this round.
- SEP = 5.5 bit times: choice of this round, the rule that splits the trace into frames (intra-frame low runs are at most 2 bit times, so the split is unambiguous). Not a chip requirement; the frame timing rules in the sheet still apply to every edge.
- LEAD = 10 ms: choice of this round, derived view only (see above).
- Undriven check (driven from setup, line low at setup_done - 1 and at end): sheet "Pins", "Frame".
- Frame count, data bytes, Manchester, start/stop bit values: sheet "Frame" and "Manchester coding".

## Choices
- Judge decodes everything itself as the primary check; sigrok is the second check on the derived view.
- Frames split on a low run of 5.5 bit times or more (choice of this round).
- Timing check: each interval between two edges is k bit times (k from rounding) within 10 percent of k x 50000 clocks. The 10 percent bound is per interval, so a 2-bit interval may be 10 percent off in total.
- Seeds this round after the settling change: 20/20 pass (seeds_dsi.log). Extremes rerun: "dsi extremes ok".
- Settling time is measured from the frame end (start bit + 21 bit times at that frame's measured rate, see line 24) to the next start bit. Required: 300000 clocks minus SETTLE_SLACK = 4 clocks (choice of this round: the fractional bit time rounds to the clock). Sheet "Settling time" states the 1-4 clock allowance.
- Selftest "timing" case moves one edge 16000 clocks (0.32 bit) early: a 10000-clock move sits at the 10 percent limit of a 2-bit interval and is accepted, so 16000 is used.
- Transactions: 3 frames (two random bytes, plus 0x00). Random bytes are at least 1.
- Run length: about 3.75 M clocks for 3 frames (3 x 1.05 M + 2 x 0.3 M), above the ~3 M target and under the 12 M hard cap. Cannot be shortened: the frame duration is fixed by the spec.

## Selftest (run_one.sh dsi)
- spec waveform, 5 ms settling: accepted (raw checks and sigrok readback)
- legal: settling 6.5 ms and 7.5 ms: accepted (raw checks and sigrok readback)
- payload bit flipped (frame 2, bit 3): rejected, data byte 0x52 vs 0x42
- missing transaction (frame 2 not sent): rejected, 2 frames vs 3
- timing, one edge 0.32 bit early (frame 2): rejected, half-bit timing
- settling time 4 ms: rejected, 240000 vs 300000 clocks
- Manchester violation (frame 2, bit 5): rejected, no mid-bit transition
- line undriven after frame 1: rejected, not driven
- result: selftest passed (2 accepted, 6 rejected); the accepted cases pass the sigrok readback, so the decoder ran.

## Feasibility on the chip
- Half-bit is a 50000-clock delay: the engine delay loop must be exact; 1 clock resolution at 60 MHz is far finer than the 10 percent tolerance.
- Output only: no synchronizer applies.
- 256 instructions per engine are enough for the frame state machine and a delay loop.
- The chip drives a logic-level line. A level shifter to the 10-15 V bus is outside this test scope.
