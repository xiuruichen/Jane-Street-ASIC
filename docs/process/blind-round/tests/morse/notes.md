# Judge notes: morse (judge only)

## Sources
- ITU-R M.1677-1 (international Morse code): dot 1 unit, dash 3, element gap 1, letter gap 3, word gap 7. Code table: letters and figures, sheet section Code.
- Unit 0.1 ms (1 unit = 6000 clocks at 60 MHz). Unit value: choice of this round (sheet "Unit and rate").
- Inter-transaction key-up gap: exactly 7 units. Choice of this round, not from ITU. Restricted from 7-20 because of the decoder (below).
- Decoder read: /usr/share/libsigrokdecode/decoders/morse/pd.py (copy in scratchpad pd_morse.py). Annotation morse=word. Option timeunit=0.000006 (6000 clocks at 1 ns per clk, write_vcd default).

## Choices (limits in judge.py, each with its source)
- UNIT 6000 clocks: sheet "Unit and rate" (choice of this round).
- TOL 0.15 unit: sheet Timing (choice of this round). Was 0.25 in round 1. Reason: timing-extreme sweep (exp_ext_morse.py, full check() with sigrok, every element and gap shifted by exactly +/-TOL: uniform, key-down/key-up split, alternating). At 0.15 all five shapes read back. At 0.2 one shape (key-down +0.2, key-up -0.2) misread J as "J---." ; at 0.25 three to four shapes misread. The decoder rounds each length to whole units and adapts its unit from every element, so a systematic bias drifts its scale. The fix is the tolerance, not the decoder.
- Float slack EPS 1e-9 units on the comparisons (0.15 and 0.2 are not exact in binary; without EPS an exact boundary shift was rejected by 1e-16).
- TXN_GAP (7, 7): sheet Timing, exact 7 units (choice of this round, see decoder note).
- TAIL 30 units: sheet Run (choice of this round).
- MAX_CLKS 4 M: bench run limit (choice of this round, sheet "Run" states it).
- Run end: key must be up at rec.end (checked). TAIL 30 units is the harness time after the last transact returns; the sheet says the last transact waits. The 30-unit key-up length after the last element is NOT checked (dropped: an early return would have failed a correct author).
- Key-down classes (under 2 units = dot, 2 or more = dash) and key-up classes (under 2 = element gap, 2 to 5 = letter gap, 5+ = word gap): implied by sheet Timing (nominal values 1/3/1/3/7 with tolerance). Judge-internal thresholds, not stated as numbers.
- transact may return any time once queued; order required. Sheet "What transact returns".
- P0 driven from setup() on, key up at setup. Sheet Pin.

## Decoder use (sigrok, second oracle)
- After the raw check, the judge writes the trace (tx net only) to VCD and runs sigrok morse=word. Output words, upper-cased, must equal the expected words exactly. Sigrok output is compared; the raw check runs first and is not replaced.
- Case handling: transaction words are uppercase; decoder prints lowercase; both sides upper-cased before compare. Sheet says case not significant.

## Decoder quirk (sigrok morse) and the restriction it forced
- Observed in an earlier session: a key-up gap over 7 units (20 units tested) drops the first element after the gap: "WC" read as "MC", "BS" read as "S".
- pd.py decode_symbols yields only (level, units) pairs found in its `symbols` table (units 1, 3 key-down; 1, 3, 7 key-up). Any other key-up length (8 or more here) prints "!!" and is not yielded. The 5-unit skip flushes the word. Not traced further than this; the observed drop is the behavioural fact used.
- Fix chosen: the sheet fixes the transaction gap at 7 units, which is in the table. With this, sigrok reads the spec waveform and the 0.2-unit legal waveform exactly.
- Gaps other than 7 were not run through the decoder in this round.

## Decoder-only case
- Decoder-only case: none inside TOL. Within TOL the raw check already fixes every element and gap length, and every ±0.15 extreme shape reads back. The only decoder-only reproduction found is the key-down +0.2 / key-up -0.2 shape (sigrok reads J as "J---."), which the raw check now rejects at TOL 0.15. Recorded here as the reason no decoder-only selftest case is included.

## Selftest (run_one.sh morse), 10 cases, rc 0
- spec, gaps 7 units: accepted (sigrok words match)
- legal, every element and gap +0.149 unit long: accepted (sigrok words match)
- legal, every element and gap -0.149 unit long: accepted (sigrok words match)
- element 0.2 unit long: rejected
- flipped dot/dash: rejected
- missing transaction: rejected (33 vs 28 pulses)
- stretched element: rejected
- 6-unit transaction gap: rejected
- 8-unit transaction gap: rejected
- P0 undriven from middle: rejected
- result: selftest passed. Seeds 20/20 pass. Extremes at TOL 0.15: all five shapes accepted (exp_ext_morse.py).

## Feasibility on the chip
- Unit is 6000 clocks. Engine minimum instruction 1 clock is far below the unit; element timing is a delay loop.
- Inputs not used. Run length about 0.5 M clocks for a short message, under 4 M MAX_CLKS.
