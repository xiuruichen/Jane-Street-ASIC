# Selvedge link: a yarn-tension head on a loom

## 1. Purpose
A loom controller supervises yarn-tension heads. Each head has its own cable to the controller, and carries a number so that swapped cables are noticed. The controller can read the tension or its peak, set a new target tension, or halt the head. **You build the head ("the device"); the controller is the peer.** The controller starts every exchange and drives the clock, also while the head replies. One request, with its reply if there is one, is one exchange.

All times are in ticks (60 ticks = 1 microsecond).

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `CLK` | in | controller | 0 |
| `P` | od (pull-up, only pulled low) | both | 1 (let go) |
| `Q` | od (pull-up, only pulled low) | both | 1 (let go) |
| `RDY` | out | device | 0 |

`P` and `Q` are called the rails. From the end of its setup the device keeps `RDY` at 0 and lets both rails go, except where this sheet says otherwise.

## 3. Cells
One pulse of `CLK` (rise, then fall) carries one **cell**. Its meaning is the state of the rails at the **rising** edge of `CLK`:

| Cell | P | Q |
|---|---|---|
| `0` | low | high |
| `1` | high | low |
| `M` (Mark) | low | low |
| Blank | high | high |

A good message never contains a Blank. `M` appears only as the first and the last cell of a message.

## 4. Rows and check bits
A message is: `M`, rows 0 to n-1, the slant row, `M`. Every row has five cells, columns 0 to 4, sent in that order.

- **Rows 0 to n-1** each carry one 4-bit number in columns 0 to 3, **highest bit first** (column 0 = bit 3). Column 4 is the **edge bit**. It makes the number of ones in the five cells **odd in rows 0, 2, 4** and **even in rows 1, 3, 5**.
- **Slant row**: five bits S0 to S4, sent S0 first. For each j, let Xj be the XOR, over all rows r = 0 to n-1, of the cell in row r, column (j + r) mod 5. Edge bits are included. In a **request** Sj = Xj. In a **reply** Sj = 1 - Xj (inverted). The slant row has no edge bit.
- 12-bit numbers take three rows, **highest four bits first**.

**Worked example.** Request to head 9, kind 5, argument 711 = 0x2C7 (n = 5):

| Row | Number | Cells |
|---|---|---|
| 0 | 9 | 1 0 0 1 1 |
| 1 | 5 | 0 1 0 1 0 |
| 2 | 2 | 0 0 1 0 0 |
| 3 | 12 | 1 1 0 0 0 |
| 4 | 7 | 0 1 1 1 0 |
| slant | | 1 0 1 1 0 |

S0 = row 0 col 0, row 1 col 1, row 2 col 2, row 3 col 3, row 4 col 4 = 1^1^1^0^0 = 1.
S2 = row 0 col 2, row 1 col 3, row 2 col 4, row 3 col 0, row 4 col 1 = 0^1^0^1^1 = 1.

## 5. Request
Row 0 is the head number: 0 to 14 for one head, 15 for all heads. Row 1 is the kind. The argument rows follow:

| Kind | Name | Argument | Result |
|---|---|---|---|
| 3 | GAUGE | 1 row, selector | selector 0: value = `tension`; selector 1: value = `peak`; selector 2 to 15: refused |
| 5 | TARGET | 3 rows, 12-bit target | `low` <= target <= `high`: done; otherwise refused |
| 10 | HALT | none | done |
| any other | | 0 to 3 rows, to be ignored | unknown |

Judge a request in this order; the first case that fits counts:

1. **Damaged**, if any of these holds: a cell between the two Marks is Blank; the number of cells between the Marks is not a multiple of 5, or is below 15; an edge bit is wrong; a slant bit is wrong; the kind is 3, 5 or 10 and the number of argument rows is not the one in the table (too few or too many, even if every edge and slant bit is right).
2. **Foreign**: the head number is neither the device's own `head` nor 15. This holds whatever the kind and the argument are, also for an unknown kind, a refused selector or a refused target.
3. **Unknown**, **refused** or **done**, according to the table.

The device **stays silent** (never pulls a rail) after a damaged request, after a foreign request, and after every request to head 15. A request to head 15 is otherwise treated like one to the device's own number. All other requests get a reply.

Every request, damaged or not, begins with `M`, ends at the next `M`, and has 6 to 30 cells between them. `CLK` never stops inside a request for longer than section 7 allows.

## 6. Reply
| Row | Content |
|---|---|
| 0 | the device's own `head` |
| 1 | code: 0 done, 1 unknown, 2 refused |
| 2 | misses: the number of damaged requests since the device's last reply (since setup, if there was none), 15 if there were more than 15 |
| 3 to 5 | a 12-bit value, only in the cases below |

- GAUGE, done: the value is the number asked for.
- TARGET, done: the value is the target received.
- TARGET, refused: the value is the nearest allowed target, which is `low` if the target was too small and `high` if it was too large.
- All other replies (HALT done, GAUGE refused, unknown) have no value rows, so n = 3.

After each reply the count of misses starts again at 0. Foreign requests and requests to head 15 do not change it. It is kept from exchange to exchange.

**Course of a reply.** After the last falling edge of `CLK` in the request, the device pulls **both** rails low: the **claim**. The claim is also the reply's first `M`. The device holds it until the controller's first clock pulse of the reply has ended. After every falling edge of `CLK` the device puts the next cell on the rails. After the falling edge that ends the last `M` it lets both rails go. The exchange is then over. A silent exchange is over at the last falling edge of `CLK` in the request.

## 7. Times

| | What | From | To | Min | Nom | Max |
|---|---|---|---|---|---|---|
| | **Kept by the controller** | | | | | |
| A | first request edge | `RDY` rises | both rails fall | 100 | 400 | none |
| B | first Mark before clock | both rails fall | first `CLK` rise | 24 | 40 | 80 |
| C | clock high | `CLK` rise | `CLK` fall | 44 | 50 | 80 |
| D | clock low inside a message | `CLK` fall | next `CLK` rise | 44 | 50 | 80 |
| E | next cell on the rails, or rails let go after the last `M` | `CLK` fall | rails change | 8 | 12 | 20 |
| F | reply clock starts | the later rail falls (claim) | first `CLK` rise | 60 | 90 | 200 |
| G | pause before a new request | last `CLK` fall of the exchange | both rails fall | 600 | | none |
| | **Kept by the device** | | | | | |
| H | claim | last `CLK` fall of the request | each rail falls | 40 | 95 | 150 |
| I | next cell on the rails, or rails let go after the last `M` | `CLK` fall | each rail change | 0 | 15 | 30 |
| J | `RDY` goes low | first `CLK` rise of the request | `RDY` falls | see section 8 | 100 | 400 |

In a reply the device changes a rail only inside window I, apart from the claim. The controller reads the rails at the rising edge of `CLK`.

## 8. RDY
- `RDY` goes high only after `transact` was called for the next exchange and all its values are loaded. It stays high until the request begins.
- It goes low once in each exchange: not before the rails fall for the request's first `M`, and at most 400 ticks after the first rising edge of `CLK`.
- It then stays low until the next exchange is prepared, and never rises before the last falling edge of `CLK` of the present exchange.
- The controller sends a request only when `RDY` is high. It waits for that at least 100,000 ticks. All 12 exchanges of a run together must be over within 1,200,000 ticks.

## 9. The exchange dict
Values may differ in every exchange. The dict does not tell which request will come.

| Key | Value |
|---|---|
| `head` | int 0 to 14, the device's own number in this exchange |
| `tension` | int 0 to 4094 |
| `peak` | int 1 to 4095, greater than `tension` |
| `low` | int 64 to 2047, smallest allowed target |
| `high` | int 2048 to 4031, largest allowed target |

## 10. What `transact` returns
It returns after the exchange is over, always a dict with exactly these four keys:

| Case | `status` (str) | `kind` | `value` |
|---|---|---|---|
| damaged | `"damaged"` | None | None |
| foreign | `"foreign"` | None | head number received (int) |
| unknown | `"unknown"` | kind received (int) | None |
| GAUGE, done | `"done"` | 3 | `tension` or `peak`, as asked for |
| GAUGE, refused | `"refused"` | 3 | selector received |
| TARGET, done | `"done"` | 5 | target received |
| TARGET, refused | `"refused"` | 5 | target received (not the nearest allowed one) |
| HALT, done | `"done"` | 10 | None |

The fourth key is `replied`: int 1 if the device sent a reply, int 0 if it stayed silent. A request to head 15 gives the same `status`, `kind` and `value` as one to the device's own number, with `replied` 0.

## 11. A complete exchange
One damaged request has come since the last reply. `transact` is called with
`{"head": 9, "tension": 640, "peak": 1502, "low": 300, "high": 2600}`. The device raises `RDY`.

1. The controller sends the request of section 4 (32 cells):
   `M 10011 01010 00100 11000 01110 10110 M`. During it `RDY` goes low.
2. The checks are right, the head is 9, and 300 <= 711 <= 2600: done. About 95 ticks after the last falling edge of `CLK` the device pulls both rails low.
3. The controller clocks out the reply (37 cells). Its rows are 9 (head), 0 (done), 1 (misses), 2, 12, 7 (value 711):
   `M 10011 00000 00010 00101 11001 01111 11110 M`.
   Here X0 to X4 are 0 0 0 0 1, so the inverted slant row is 1 1 1 1 0.
4. The device lets both rails go. The misses are now 0. `transact` returns
   `{"status": "done", "kind": 5, "value": 711, "replied": 1}`.
