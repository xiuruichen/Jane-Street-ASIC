# Castwalk: pattern feed for a knitting carriage

## Purpose
A pattern controller (the **device**, which you build) feeds instructions to the carriage of a knitting machine (the **peer**). The carriage takes each small step only when its needle magnets are ready, so there is no clock rate: the device requests every step on `STEP` and the carriage acknowledges it on `TOOK`. Information flows only from the device to the carriage.

There is **no check field, no reply deadline and no error handling**. The carriage never refuses or reports anything.

One tick is 1/60 microsecond. All times are in ticks.

## Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `L0` | out | device | 0 | lane, bit 0 (value 1) of the position |
| `L1` | out | device | 0 | lane, bit 1 (value 2) of the position |
| `L2` | out | device | 0 | lane, bit 2 (value 4) of the position |
| `STEP` | out | device | 0 | each edge, rising or falling, requests one step |
| `TOOK` | in | peer | 0 | each edge acknowledges one step |

There is no ready wire. The device starts every exchange. From the end of its setup on, the device keeps all its outputs at idle whenever no exchange is running.

## Steps
The three lanes show a **position** P = L0 + 2·L1 + 4·L2, from 0 to 7. Every message starts from position 0 (idle). For one step the device

1. sets the lanes to the new position,
2. inverts `STEP`,
3. waits until `TOOK` has changed to the same level as `STEP`. There is no time-out: it waits as long as it takes. Only the `TOOK` edge allows it to go on, never the passing of time; the carriage sometimes stalls for much longer than usual (see Times).

So the first step of a message is a rising edge of `STEP`, the second a falling edge, and so on. `STEP` changes only once per step and never before the previous step was acknowledged.

## Coding: the advance
What a step means is given by its **advance**, not by the position itself: new P = (old P + advance) mod 8. The advance is never 0.

| Advance | Meaning as first step of a message | Meaning in every later step |
|---|---|---|
| 1, 2, 3, 4 | not used | **crumb** 0, 1, 2, 3 (two bits of data; advance = crumb + 1) |
| 5 | **open** a `knit` message | **knot**: separates two fields |
| 6 | **open** a `rack` message | **twin**: the byte before once more |
| 7 | **open** a `halt` message | **close**: end of the message |

## Fields
- **Number:** the value is written in base 4 and sent as crumbs, **least significant crumb first**, with as few crumbs as possible (no leading zeros of the value are sent). The value 0 is one crumb 0. Example: 6 = 1·4 + 2 is sent as crumb 2, crumb 1.
- **Single crumb:** exactly one crumb.
- **Pair:** exactly two crumbs, least significant first, zeros included.
- **Bytes:** in list order, first byte first. A byte is exactly four crumbs, least significant first (bits 1..0, then 3..2, 5..4, 7..6). **Twin rule:** a byte that is equal to the byte directly before it in the list is always sent as one single twin step instead of its four crumbs. This holds for each such byte: three equal bytes in a row are four crumbs, twin, twin.

## Messages
Every message is: open, first field, knot, next field, ..., last field, close. There is exactly one knot between two fields, and none after the open or before the close.

| Kind | Open advance | Fields in this order |
|---|---|---|
| `knit` (knit one course) | 5 | yarn (single crumb), course (number), needles (bytes) |
| `rack` (shift the needle bed) | 6 | side (single crumb: 0 if offset ≥ 0, 1 if offset < 0), distance = absolute value of offset (number) |
| `halt` (stop the carriage) | 7 | reason (pair), wait in seconds (number) |

## End of a message
Count the steps of the message from open to close, both included.

- **Even count:** after the close is acknowledged, `STEP` and `TOOK` are both 0. The device sets the lanes to 0 (if they are not 0 already). `STEP` does not move.
- **Odd count:** after the close is acknowledged, `STEP` and `TOOK` are both 1. The device sets the lanes to 0 (if they are not 0 already), then makes one more falling edge on `STEP`, the **home edge**, and waits for `TOOK` to fall. The lanes stay at 0. The home edge keeps the times below like any step, but it carries no meaning and is not counted as a step.

The exchange is over when all lanes, `STEP` and `TOOK` are 0. `transact` returns only after that: at the moment it returns, all lanes are already at 0 on the wires. They stay there until the next exchange.

## Times

| | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| Hold (device) | `TOOK` edge | first lane edge after it | 20 | 40 | none |
| Setup (device) | last lane edge | next `STEP` edge | 40 | 60 | none |
| Pace (device) | `TOOK` edge | next `STEP` edge, also when no lane changes | 60 | 100 | none |
| Acknowledge the open (peer) | first `STEP` edge of a message | `TOOK` edge | 30 | 2000 | 12000 |
| Acknowledge any other step or the home edge (peer) | `STEP` edge | `TOOK` edge | 30 | 300 | 900 |
| Stall (peer), in place of either time above | `STEP` edge | `TOOK` edge | 20000 | 30000 | 40000 |

- The carriage stalls three times in a run. A stall can come at any `STEP` edge, including the open, the close and the home edge, and is not announced.
- Lanes do not change from a `STEP` edge until the hold time after the `TOOK` edge that answers it is over. This also holds after the close and after the home edge.
- Between a `TOOK` edge and the next `STEP` edge the lanes need not change at the same moment, but each lane changes at most once. The same is true before the first `STEP` edge of a message and for the return of the lanes to 0 at its end.
- "None" means that no single step of the device has a deadline. The peer only gives up when it waits more than **150,000** ticks for a `STEP` edge, counted from the call of `transact` or from its last `TOOK` edge; an edge after exactly 150,000 ticks is still accepted. The length of the complete run is limited as well, see below.
- The device starts exchange k only after `transact` was called for it, and sends exactly one message per exchange. Any pause between exchanges is allowed, within the limit of the run.
- **Limit of the run:** a run has 11 exchanges with together at most 158 `STEP` edges, home edges included, and must be finished within 1,200,000 ticks. The acknowledge times of the peer, stalls included, take at most 385,000 of these. The other 815,000 are for the device and the pauses between exchanges. For example, an average of 4000 ticks from a `TOOK` edge (or the call of `transact`) to the next `STEP` edge uses at most 632,000 and leaves 183,000 for the pauses.

## Exchange dict
Key `kind` is a str; it decides which other keys are present. No other keys occur, and all values are in range.

| `kind` | Other keys |
|---|---|
| `"knit"` | `yarn`: int 0..3; `course`: int 0..4095; `needles`: list of 1 to 8 ints, each 0..255 |
| `"rack"` | `offset`: int -60..60 |
| `"halt"` | `reason`: int 0..15; `wait`: int 0..600 |

## Return value of `transact`
In every case a dict with exactly these two keys:

- `"steps"`: int, number of steps from open to close, both included, without the home edge;
- `"twins"`: int, number of twin steps in the message (0 for `rack` and `halt`).

## Worked exchange 1: even count
`{"kind": "knit", "yarn": 1, "course": 6, "needles": [27, 27, 228]}`

27 = binary 00 01 10 11, sent as crumbs 3, 2, 1, 0. 228 = binary 11 10 01 00, sent as crumbs 0, 1, 2, 3.

| Step | Meaning | Advance | Position | L2 L1 L0 | `STEP` goes to |
|---|---|---|---|---|---|
| 1 | open knit | 5 | 5 | 1 0 1 | 1 |
| 2 | yarn, crumb 1 | 2 | 7 | 1 1 1 | 0 |
| 3 | knot | 5 | 4 | 1 0 0 | 1 |
| 4 | course, crumb 2 | 3 | 7 | 1 1 1 | 0 |
| 5 | course, crumb 1 | 2 | 1 | 0 0 1 | 1 |
| 6 | knot | 5 | 6 | 1 1 0 | 0 |
| 7 | byte 27, crumb 3 | 4 | 2 | 0 1 0 | 1 |
| 8 | crumb 2 | 3 | 5 | 1 0 1 | 0 |
| 9 | crumb 1 | 2 | 7 | 1 1 1 | 1 |
| 10 | crumb 0 | 1 | 0 | 0 0 0 | 0 |
| 11 | twin (27 again) | 6 | 6 | 1 1 0 | 1 |
| 12 | byte 228, crumb 0 | 1 | 7 | 1 1 1 | 0 |
| 13 | crumb 1 | 2 | 1 | 0 0 1 | 1 |
| 14 | crumb 2 | 3 | 4 | 1 0 0 | 0 |
| 15 | crumb 3 | 4 | 0 | 0 0 0 | 1 |
| 16 | close | 7 | 7 | 1 1 1 | 0 |

After `TOOK` has fallen for step 16 and the hold time is over, the lanes go to 0. There is no home edge. `transact` returns `{"steps": 16, "twins": 1}`.

With nominal times the start looks like this: tick 0 lanes to 5; 60 `STEP` rises; 2060 `TOOK` rises; 2100 lanes to 7; 2160 `STEP` falls; 2460 `TOOK` falls; 2500 lanes to 4; 2560 `STEP` rises.

## Worked exchange 2: odd count
`{"kind": "rack", "offset": -3}`

| Step | Meaning | Advance | Position | `STEP` goes to |
|---|---|---|---|---|
| 1 | open rack | 6 | 6 | 1 |
| 2 | side, crumb 1 | 2 | 0 | 0 |
| 3 | knot | 5 | 5 | 1 |
| 4 | distance, crumb 3 | 4 | 1 | 0 |
| 5 | close | 7 | 0 | 1 |
| - | home edge | - | 0 | 0 |

The lanes are already at 0 after the close, so they do not change before the home edge; the home edge comes at least 60 ticks after the `TOOK` edge of step 5. After `TOOK` has fallen, `transact` returns `{"steps": 5, "twins": 0}`.
