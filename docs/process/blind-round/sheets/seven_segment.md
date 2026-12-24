# Protocol sheet: seven-segment display, 8 pins

## Spec
Standard seven-segment hex encoding, en.wikipedia.org/wiki/Seven-segment_display (no bus protocol; segment names a to g, plus decimal point dp).

## Chip role
Driver. The chip drives all eight pins of a common-cathode display: a lit segment is pin high, an unlit segment is pin low.

## Pins
- P0: a, P1: b, P2: c, P3: d, P4: e, P5: f, P6: g, P7: dp.
- All eight pins are outputs. They must be driven from the moment setup() returns until the end of the run, including while a segment is off (drive low).
- Polarity: high = lit, low = unlit. Idle (blank display): all pins low.

## Transactions
`transact` takes a dict `{"digits": str, "dp": [int]}`.
- `digits`: 3, 4 or 6 characters from 0-9 and A-F. No two equal characters in a row.
- `dp`: one 0 or 1 per character; 1 lights the decimal point of that character.

Characters are shown in order, left to right as given. The display shows the characters one after another, with a blank display between each transaction and before the next transaction's first character.

## What transact returns
transact may return at any time once the transaction is queued. It does not have to wait for the display to finish, except that the last transact must wait (see Run).

## Display rules
- Each character appears as one complete state: all eight pins change in the same clock, with no intermediate state.
- Each state is held for at least 1 clock. Hold times may vary between states.
- The display is blank after setup() returns, after each transaction, and at the end of the run.
- A dp is lit only with a visible character; a blank has no dp.

## Required waits
None.

## Run
The bench runs for at most 3000000 clocks (50 ms). The run ends 2000 clocks after the last transact returns. The display must be blank at that time, so the last transact waits until its last character has been shown and the display is blank again.

## Encoding
Lit segments for each character:
0 abcdef, 1 bc, 2 abdeg, 3 abcdg, 4 bcfg, 5 acdfg, 6 acdefg, 7 abc, 8 abcdefg, 9 abcdfg, A abcefg, B cdefg, C adef, D bcdeg, E adefg, F aefg.
