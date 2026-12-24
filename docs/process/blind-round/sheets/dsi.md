# Protocol sheet: DSI (Digital Serial Interface), forward channel

## Spec
Tridonic "DSI Spezifikation", V2.0, 20.07.2001, forward channel (Vorwärtskanal): frame structure, Manchester coding, bit timing, settling time.

## Chip role
The chip is the sender of the forward channel (controller). The test device is a DSI ballast receiving the frames. One-way only: the back channel is not used in this round.

## Pins (chip side)
- P0: DSI line, logic level (logic 1 = high, logic 0 = low). Push-pull output.

Drive P0 from setup() on. The line is low (idle) when setup() returns. Any undriven output fails.

## Bit timing
- 1200 baud. One transmission bit is 833.3 us, tolerance plus or minus 10 percent.
- At 60 MHz one transmission bit is 50000 clocks at the nominal rate.
- The tolerance applies to every interval between two line edges: an interval of k transmission bits must be k x 50000 clocks, within 10 percent of that value.

## Frame
One frame, in time order:
1. Start bit: logic 1, one transmission bit, not Manchester coded.
2. Data byte: 8 information bits, Manchester coded, MSB first (D7 first). Each information bit is two transmission bits (1.667 ms, 100000 clocks, for both halves together; each half is 833.3 us, 50000 clocks).
3. Stop bits: 4 bits of logic 0, not Manchester coded.

A frame is 21 transmission bits (17.5 ms). The line is low between frames and after the last frame.

Each frame must carry the data byte of exactly one transaction, in the order given. No extra frames.

## Manchester coding
Logic 1 = high in the first transmission bit, low in the second. Logic 0 = low in the first, high in the second. The change in the middle of every information bit is required.

## Transactions
`transact` takes one dict per transaction:
- `data`: int 0 to 255, the data byte of one frame.

Frames go out in the order given. `transact` returns None. It may return at any time once its frame is queued, except that the last transact must wait (see Run).

## Settling time
At least 5 ms between two frames: from the end of the 4th stop bit to the start bit (rising edge) of the next frame. Any longer gap is allowed.
The end of a frame is 21 transmission bits after its start bit, counted at that frame's own bit rate: a frame that runs 10 percent fast ends 10 percent earlier in clocks. 5 ms is 300000 clocks. The bench measures to the clock, so a settling time 1 to 4 clocks short of 300000 is not a failure (rounding of the fractional bit time).

## Allowed gaps
Any settling time of 5 ms or more between frames. No other waits are required.

## Run
The bench runs for at most 6000000 clocks (100 ms). The run ends 1100000 clocks after the last transact returns, so the last transact must wait until its frame is complete. Every other frame must be complete before the run ends.
