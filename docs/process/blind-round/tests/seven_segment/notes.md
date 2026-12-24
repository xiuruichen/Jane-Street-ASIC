# Judge notes: seven_segment (judge only)

Decoder-only case: none constructed. The raw check (one clock per display change, blank at setup-1 and end) runs before the sigrok readback and already catches every change the decoder could report.

## Sources
- Common-cathode/common-anode seven-segment digit: segment a..g and decimal point dp, standard segment naming (Wikipedia "Seven-segment display" for segment letters and hex-digit glyphs). Glyph table for 0-9 and A-F follows the common layout; the glyph table is fixed in the sheet.
- Judge checks segment pins as active-high segment lit, per the sheet.

## Choices
- Pins P0..P6 = a..g, P7 = dp. Each pin has a drv_<pin> net; all pins driven from setup() on.
- Blank (all segments off) at start-1 and at end.
- Each state change lands on exactly one clock (a state is a 7-bit + dp vector). Holds of at least 1 clock; the varied-hold accept case uses 60-900 clocks.
- Digits 3, 4, 6 chosen from 0-9 and A-F with no equal consecutive characters.
- transact may return any time once queued; order and blanks between transactions must hold.
- Sigrok seven_segment decoder used as a cross-check only: annotation "seven_segment=decoded-digit" compared to the expected text per state.

## Selftest (run_one.sh seven_segment)
- spec waveform: accepted
- varied holds (60-900 clocks): accepted
- flipped segment: rejected
- missing transaction: rejected (16 vs 11 changes)
- one pin one clock late: rejected (17 clocks)
- wrong dp: rejected
- pin d undriven from state 5: rejected
- result: selftest passed (2 accepted, 5 rejected)

## Feasibility on the chip
- Outputs are plain pin levels; engine minimum instruction 1 clock at 60 MHz gives hold granularity of 16.67 ns.
- Holds of 1 clock are the minimum; no synchronizer applies (outputs only).
- Run length short (about 0.1 M clocks for 3-6 digits), under MAX_CLKS.
- MAX_CLKS 3 M: choice of this round, bench run cap (sheet "Run" states it).
- TAIL 2000: choice of this round, clocks the harness runs after the last transact returns. Sheet "Run" states it. The display blank at that time is checked.
- HOLD 300: selftest waveform only, not a judge rule.
