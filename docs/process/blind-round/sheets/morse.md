# Protocol sheet: International Morse code on one keying pin

## Spec
ITU-R M.1677-1, "International Morse code", 2009. https://www.itu.int/dms_pubrec/itu-r/rec/m/R-REC-M.1677-1-200910-I!!PDF-E.pdf

## Chip role
Sender. The chip keys the line; the line is the only signal.

## Pin
- P0: key output. High = key down (carrier on). Low = key up.
- P0 must be driven from setup() return onwards. Idle is low (key up).

## Unit and rate
One time unit = 0.1 ms = 6000 clocks at 60 MHz. This is the only unit used. Dot = 1 unit, dash = 3 units.

## Timing
- Dot or dash: key down for 1 unit (dot) or 3 units (dash), each within 0.15 unit.
- Gap between elements of one letter: key up for 1 unit, within 0.15 unit.
- Gap between letters of one word: key up for 3 units, within 0.15 unit.
- Gap between words of one transaction: key up for 7 units, within 0.15 unit.
- Gap between two transactions: key up for exactly 7 units, within 0.15 unit, measured the same way. A transaction boundary is a word gap.

## Transactions
`transact` takes a dict `{"words": [...]}`. Each word is 1 to 3 characters from A-Z and 0-9, sent in the order given. Words are sent in the order of the transactions, then the order within each transaction. Case is not significant in the words.

## What transact returns
transact may return at any time once the transaction is queued. It does not have to wait for the keying to finish, except that the last transact must wait (see Run). Order of transactions must hold on the line, and the chip must not drop or reorder characters.

## Required waits
None beyond the gaps above.

## Run
The bench runs for at most 4000000 clocks (about 67 ms). The run ends 30 units (180000 clocks) after the last transact returns, and the key must be up at that time. So the last transact waits until its last element has been keyed, then returns.

## Code
ITU-R M.1677-1 letter and figure table. Characters are A-Z and 0-9 only. A letter is its elements in order: dot, dash, with the element gap between them.
