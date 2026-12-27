# QUARTERDECK: a power-budget link

## 1 Purpose
A supply shelf (the **device**, which you build) feeds four power rails. A load (the **peer**) asks it for current, gives current back, reads the headroom of the rails, or leaves a note for the operator. The load starts every exchange. The device supplies the clock, decides by itself and replies within 8 µs. Currents are whole numbers from 0 to 4095 (units of 10 mA).

All times are in ticks; 60 ticks are 1 µs. All times are measured between edges on the wires.

## 2 Wires

| Name | Kind | Driven by | Idle | Use |
|---|---|---|---|---|
| RDY | out | device | 0 | high: ready for the next exchange |
| HAIL | in | peer | 0 | high during the request |
| BEAT | out | device | 0 | clock, for request and reply |
| PA, PB | in | peer | 0, 0 | request data |
| DA, DB | out | device | 0, 0 | reply data |

From the end of its setup on, the device keeps its four outputs at the idle level whenever this sheet does not ask for something else.

## 3 Coding: the quarter and the ring
The unit of data is the **quarter**, a number from 0 to 3 (two bits). One BEAT pulse (low, high, low) carries one quarter.

The two data wires of a sender (PA, PB or DA, DB) stand at one of four **positions** on a ring:

| Position | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| A (PA or DA) | 0 | 1 | 1 | 0 |
| B (PB or DB) | 0 | 0 | 1 | 1 |

A quarter of value q is sent by moving q positions forward: new position = (old position + q) mod 4. For q = 0 the wires do not change. Every request and every reply starts from position 0, the idle level. After its message the sender returns both wires to 0; this return carries no data.

A field of n quarters holds a number from 0 to 4^n - 1 and is sent **lowest quarter first**. Example: 1000 in 6 quarters is sent as 0, 2, 2, 3, 3, 0 (0 + 2·4 + 2·16 + 3·64 + 3·256 + 0·1024).

## 4 Requests (peer to device)
Every request starts with three fields of one quarter each: KIND, RAIL (0 to 3), MODE. The body depends on KIND.

| KIND | Name | Meaning of MODE | Body | Quarters in all |
|---|---|---|---|---|
| 0 | ASK | 0 whole, 1 part, 2 half, 3 quote | AMOUNT, 6 quarters | 9 |
| 1 | PROBE | number of rails to report, minus 1 | none | 3 |
| 2 | NOTE | number of byte pairs, minus 1 | 2·(MODE+1) bytes, 4 quarters each, first byte first | 3 + 8·(MODE+1) |
| 3 | YIELD | reason, 0 to 3, only passed on to the user | AMOUNT, 6 quarters | 9 |

AMOUNT is 0 to 4095. Bytes are 0 to 255.

## 5 Decisions and replies (device to peer)
The values `headroom`, `floor` and `cap` come from the exchange dict (section 8). H is `headroom[RAIL]`. Every reply starts with LEAD, one quarter. All other reply fields have 6 quarters.

**ASK**: reply LEAD, GRANT, LEFT (13 quarters). Let V = max(0, H - floor). Take the first line that applies:

1. AMOUNT ≤ V, any MODE: LEAD = 2, GRANT = AMOUNT.
2. MODE 1 or 3, and V > 0: LEAD = 1, GRANT = V.
3. MODE 2, with h = AMOUNT / 2 rounded down, and 0 < h ≤ V: LEAD = 1, GRANT = h.
4. Otherwise: LEAD = 0, GRANT = 0.

LEFT = H - GRANT for MODE 0, 1 and 2. For MODE 3 (a quote, nothing is taken) LEFT = H.

**PROBE**: reply LEAD = 3, then MODE + 1 fields with the headroom of rails RAIL, RAIL+1, ... (after rail 3 comes rail 0): 1 + 6·(MODE+1) quarters. The headrooms are sent as they are in the dict; `floor` is not subtracted.

**YIELD**: reply LEAD, LEFT (7 quarters). If H + AMOUNT ≤ cap: LEAD = 2, LEFT = H + AMOUNT. Otherwise LEAD = 1, LEFT = cap.

**NOTE**: no reply. BEAT, DA and DB stay at 0 after the request.

The decisions change nothing for later exchanges: each exchange uses only the values of its own dict.

## 6 Course of an exchange
1. `transact` is called. The device loads the values and then raises RDY. There is no limit for how long this takes, except that the whole run must end within 1,200,000 ticks.
2. The peer raises HAIL. The device lowers RDY.
3. The device gives exactly as many BEAT pulses as the request has quarters; it learns the number from KIND and MODE. The peer changes PA and PB after each rise of BEAT.
4. After the last pulse the peer lowers HAIL and in the same moment returns PA and PB to 0. They stay 0 until the next request.
5. Unless the request was a NOTE, the device sends its reply, with exactly one BEAT pulse for each quarter. The peer reads DA and DB at each rise of BEAT. Then the device returns DA and DB to 0.
6. The exchange is over: after a NOTE when HAIL has fallen, otherwise when the last pulse of the reply has ended and DA and DB are both back at 0. `transact` must not return before the exchange is over, so RDY cannot rise for the next exchange before that either.

RDY rises exactly once per exchange, and only after `transact` was called for that exchange. It does not fall before HAIL rises. After the last exchange it stays low.

DA and DB stay at 0 from the start of the exchange until HAIL has fallen.

## 7 Times

| | Time | Min | Nominal | Max | Kept by |
|---|---|---|---|---|---|
| T1 | RDY rises to HAIL rises | 100 | 400 | 2000 | peer |
| T2 | HAIL rises to RDY falls | 0 | 100 | 300 | device |
| T3 | HAIL rises to first BEAT rise | 120 | 240 | 600 | device |
| T4 | BEAT high, every pulse | 48 | 60 | 72 | device |
| T5 | BEAT low, between two pulses of the same message | 48 | 60 | 120 | device |
| T6 | BEAT rises to PA and PB show the new position | 4 | 15 | 30 | peer |
| T7 | last BEAT fall of the request to HAIL falls | 60 | 100 | 200 | peer |
| T8 | **reply deadline:** HAIL falls to first BEAT rise of the reply | 60 | 200 | 480 | device |
| T9 | DA or DB changes to next BEAT rise | 12 | 30 | - | device |
| T10 | BEAT falls to next change of DA or DB | 12 | 30 | - | device |
| T11 | last BEAT fall of the reply to DA and DB both back at 0 | 12 | 30 | 200 | device |

PA and PB hold each position from T6 after a rise of BEAT until at least 4 ticks after the next rise. The last position holds until HAIL falls.

DA and DB are steady while BEAT is high. Before the first pulse of the reply (after HAIL has fallen), between two pulses, and after the last pulse, each of the two wires changes at most once. They need not change at the same moment.

## 8 Interface to the user
Exchange dict, the same keys for every exchange:

| Key | Value |
|---|---|
| `headroom` | list of 4 ints, 0 to 4095: headroom of rails 0, 1, 2, 3 |
| `floor` | int, 0 to 4095: part of the headroom that is never granted |
| `cap` | int, 0 to 4095: highest headroom that a YIELD can lead to; never below any value in `headroom` |

The dict does not say which request will come.

`transact` returns a dict with exactly these keys. All values are plain ints except `kind` (str) and `data` (list of int).

| Request | Return value |
|---|---|
| ASK | `{"kind": "ASK", "rail": RAIL, "mode": MODE, "amount": AMOUNT, "lead": LEAD, "grant": GRANT, "left": LEFT}` |
| PROBE | `{"kind": "PROBE", "rail": RAIL, "count": MODE + 1}` |
| NOTE | `{"kind": "NOTE", "rail": RAIL, "data": [bytes in the order received]}` |
| YIELD | `{"kind": "YIELD", "rail": RAIL, "mode": MODE, "amount": AMOUNT, "lead": LEAD, "left": LEFT}` |

## 9 Check rule and errors
There is no check field and no error handling. The peer sends only complete requests as described in section 4 and keeps its times, so no error case occurs. Every value of KIND, RAIL and MODE is valid. A refused ASK (LEAD = 0) is a normal reply. Nothing is ever repeated.

## 10 A complete exchange
Dict: `{"headroom": [300, 1200, 850, 0], "floor": 100, "cap": 4000}`. The peer asks for 1000 on rail 2, MODE 1 (part).

RDY rises; 400 ticks later HAIL rises; 100 ticks after that RDY falls; 240 ticks after the rise of HAIL the first of 9 pulses starts.

| Request | KIND | RAIL | MODE | AMOUNT = 1000 |
|---|---|---|---|---|
| Quarters | 0 | 2 | 1 | 0 2 2 3 3 0 |
| Positions | 0 | 2 | 3 | 3 1 3 2 1 1 |
| PA PB | 00 | 11 | 01 | 01 10 01 11 10 10 |

100 ticks after the last fall of BEAT, HAIL falls and PA, PB return to 00.

The device decides: H = 850, V = 750, 1000 > 750, MODE 1, so LEAD = 1, GRANT = 750, LEFT = 100. The first of 13 pulses rises 200 ticks after HAIL fell.

| Reply | LEAD | GRANT = 750 | LEFT = 100 |
|---|---|---|---|
| Quarters | 1 | 2 3 2 3 2 0 | 0 1 2 1 0 0 |
| Positions | 1 | 3 2 0 3 1 1 | 1 2 0 1 1 1 |
| DA DB | 10 | 01 11 00 01 10 10 | 10 11 00 10 10 10 |

30 ticks after the last fall of BEAT, DA returns to 0 (DB is 0 already). `transact` returns
`{"kind": "ASK", "rail": 2, "mode": 1, "amount": 1000, "lead": 1, "grant": 750, "left": 100}`.
