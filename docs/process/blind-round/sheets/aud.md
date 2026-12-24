# Protocol sheet: AUD branch trace (Renesas SH7058)

## Spec
Renesas SH7058 F-ZTAT Hardware Manual, Rev. 3.0 (09/04): section 20.3 Branch Trace Mode (pp. 732-734, figures 20.2 and 20.3), table 27.17 and figure 27.26 (branch trace timing, pp. 996-997), table 27.7 (clock cycle time, p. 976).

## Chip role
The chip is the traced processor: it drives the trace clock, the sync line and the four data lines. The debugger only listens. Reset and mode pins (AUDRST, AUDMD) are not part of this round: branch trace mode is already selected.

## Pins (chip side)
- P0: AUDCK, trace clock
- P1: AUDSYNC, active low, low while an address is on the data lines
- P2: AUDATA0 (least significant bit of a nibble)
- P3: AUDATA1
- P4: AUDATA2
- P5: AUDATA3

Drive all six pins from setup() on. Before the first AUDCK rising edge, AUDSYNC is high and AUDATA3-0 is 0011. Pins are push-pull outputs; an undriven pin fails.

## Rate
AUDCK is the processor's peripheral clock: one period is one tcyc, 50 to 100 ns, which is 3 to 6 clocks at 60 MHz. AUDCK is high for 40 % to 60 % of every period, so in whole clocks the usable periods are 4 (high 2), 5 (high 2 or 3) and 6 (high 3).

AUDCK runs without a pause from its first rising edge to the end of the run, also between branches and after the last one.

## Timing
AUDSYNC and AUDATA3-0 change only 0 to 40 ns after an AUDCK rising edge: in the same clock as the edge, or 1 or 2 clocks later. The debugger takes the values at the next rising edge. A change on the edge itself belongs to the next rising edge.

## Sequence
One value of AUDSYNC and AUDATA3-0 per AUDCK period:
1. Idle: AUDSYNC high, AUDATA3-0 = 0011.
2. Header, one period: AUDSYNC high, AUDATA3-0 = 10xx. The two low bits give the address size: 00 = 4 bits, 01 = 8 bits, 10 = 16 bits, 11 = 32 bits.
3. Address: AUDSYNC low, one nibble per period, A3-A0 first, then A7-A4 and so on up to the size (1, 2, 4 or 8 nibbles).
4. At least one idle period (AUDSYNC high, 0011) before the next header.

The size is the smallest one that is enough: the new address is compared with the previous address sent. 4 bits if A31-A4 match, 8 bits if A31-A8 match, 16 bits if A31-A16 match, otherwise 32 bits. Before the first branch the compared address is 0x00000000.

## Transactions
`transact` takes one dict per transaction:
- `dest`: int, the 32-bit branch destination address, always even

There are eight transactions. The addresses are chosen at random by the test so that all four sizes occur. Send exactly one branch per transaction, in the order given. A branch is never interrupted by the next one in this round.

## transact and waits
`transact` returns None. It may return before its branch is on the pins, except that the last transact must wait (see Run).

## Allowed gaps
Any number of idle periods, at least one, between two branches.

## Run
The bench runs for at most 1000000 clocks. The run ends 2000 clocks after the last transact returns, and AUDCK must still be running then. The last transact must return only when its branch is on the pins or will be complete, with one idle period after it, inside those 2000 clocks.
