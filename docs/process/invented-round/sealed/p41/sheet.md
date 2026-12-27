# HAGGLE: a bargaining link between a controller and a dosing pump

## 1. Purpose
A controller (**the device**, which you build) wants a portion of liquid from one bay of a dosing pump (**the pump**, on the other side of the wires). It asks for an amount. The pump quotes what it can give and how pure it is. The device decides at once, from limits its user set beforehand, whether to take or to pass. If it takes, the pump delivers and sends a slip.

There is no fixed bit rate. The device requests every step on one wire and the pump acknowledges it on another. All times are in ticks (60 ticks = 1 microsecond).

## 2. Wires

| Name | Kind | Driven by | Idle | Meaning |
|---|---|---|---|---|
| OPEN | out | device | 0 | high during an exchange |
| STEP | out | device | 0 | each change requests one step |
| GOT | in | pump | 0 | each change acknowledges one step |
| DEAL | out | device | 0 | high: the quote is accepted |
| LA, LB, LC | od | both, only pulled low | 1 | the three lanes, which carry the symbols |

Once the device's setup is over, and whenever no exchange is running, OPEN, STEP and DEAL are 0 and the device pulls no lane low.

## 3. Symbols
Each step carries one symbol, given by which lanes are low. At least one lane is always low and never all three.

| Symbol | Lanes low | Lanes high |
|---|---|---|
| 0 | LA | LB, LC |
| 1 | LB | LA, LC |
| 2 | LC | LA, LB |
| 3 | LA, LB | LC |
| HEAD | LB, LC | LA |
| TAIL | LA, LC | LB |

Symbols 0 to 3 are *dibits* (two bits, value = low bit + 2 x high bit).

## 4. Steps
STEP and GOT are both 0 when OPEN rises. A step is one change of STEP (rising or falling), answered by a change of GOT to the same level. So step 1 raises both, step 2 lowers both, and so on. The device makes no further change of STEP before GOT has answered. There are three sorts of step:

- **Device talks.** The device puts the symbol on the lanes, then changes STEP. The lanes stay unchanged until the answering GOT edge. After it the device may change them.
- **Pump talks.** The device pulls no lane low. It changes STEP, the pump puts its symbol on the lanes and then changes GOT. The symbol is valid at the GOT edge and stays until the next STEP edge or until OPEN falls.
- **Handover.** After a QUOTE the device makes one step that carries no symbol. The pump lets go of all lanes and then changes GOT. From that GOT edge on the device may pull lanes low again.

When the pump begins to talk, no handover step is needed. The device lets go of all lanes before the first STEP edge of the pump's message, and pulls none low from then until the handover's GOT edge or, if there is no handover, until the end of the exchange.

## 5. Messages
Every message is: HEAD, body, two parity dibits, TAIL, one symbol per step. The body is made of the fields below in the order given. Every field is sent **lowest dibit first**.

| Message | Sender | Body fields (bits) | Body dibits | Steps |
|---|---|---|---|---|
| ASK | device | kind = 1 (2), bay (6), want (12) | 10 | 14 |
| QUOTE | pump | kind = 1 (2), offer (12), grade (4) | 9 | 13 |
| SHUT | pump | kind = 2 (2), wait (8) | 5 | 9 |
| TAKE | device | kind = 2 (2), amount (12) | 7 | 11 |
| PASS | device | kind = 3 (2), reason (2) | 2 | 6 |
| SLIP | pump | kind = 3 (2), lot (16), left (12) | 15 | 19 |

All fields are unsigned. `offer` is the amount the pump can give, `grade` its purity (15 is purest), `wait` the minutes until a closed bay opens, `lot` the number of the batch, `left` the amount left in the bay.

### Parity
Number the body bits in the order of sending: dibit i (from 0) holds bit 2i as its low bit and bit 2i+1 as its high bit. The kind field is included; HEAD and TAIL are not. For bit number j ("div" is division rounded down):

- p0 = XOR of all bits with j mod 3 = 0
- p1 = XOR of all bits with j mod 3 = 1
- p2 = XOR of all bits with j mod 3 = 2
- p3 = 1 XOR (XOR of all bits for which j div 3 is odd)

First parity dibit = p0 + 2 x p1. Second parity dibit = p2 + 2 x p3.

**Example:** ASK with bay = 37, want = 601. Kind gives dibit 1; bay gives 1 1 2; want gives 1 2 1 1 2 0. Body: `1 1 1 2 1 2 1 1 2 0`. The bits that are 1 have the numbers 0, 2, 4, 7, 8, 11, 12, 14, 17.
j mod 3 = 0: 0, 12 (two), so p0 = 0. j mod 3 = 1: 4, 7 (two), so p1 = 0. j mod 3 = 2: 2, 8, 11, 14, 17 (five), so p2 = 1. j div 3 odd: 4, 11, 17 (three), so p3 = 1 XOR 1 = 0.
Parity dibits: 0, then 1. On the lanes: `HEAD 1 1 1 2 1 2 1 1 2 0 0 1 TAIL`.

## 6. The exchange
The device starts exchange k once `transact` has been called for it, and not before.

1. The device raises OPEN and sends ASK.
2. The pump talks. The symbol after HEAD, the kind, tells whether it is a QUOTE or a SHUT.
3. **After SHUT** the device makes no further step. It closes the exchange (section 7).
4. **After QUOTE** the device compares: the amount is good if offer >= least; the grade is good if quoted grade >= the user's grade.
   - **Both good:** the device raises DEAL, makes the handover step and sends TAKE with amount = the smaller of want and offer. The pump then talks and sends SLIP. After SLIP the device closes the exchange. DEAL stays high without a break from its rise, through the handover step, TAKE and SLIP, until OPEN falls.
   - **Otherwise:** DEAL stays low. The device makes the handover step and sends PASS with reason = 1 if only the amount is not good, 2 if only the grade is not good, 3 if neither is good. The pump does not answer PASS. The device closes the exchange.

DEAL is never high in an exchange that ends with SHUT or PASS.

**Errors:** this link has no error handling. The pump always acknowledges in time, always sends one of the messages above in its proper place and always with correct parity. The device need not check the parity it receives, and there are no timeouts, repeats or error replies.

## 7. Times

| No. | Time | Min | Nominal | Max |
|---|---|---|---|---|
| T1 | OPEN rises to first STEP edge | 60 | 100 | 400 |
| T2 | GOT edge to next STEP edge, except where T3 applies | 40 | 90 | 400 |
| T3 | **Reaction deadline:** GOT edge of the TAIL of a QUOTE to the STEP edge of the handover; GOT edge of the TAIL of a SHUT or SLIP to the fall of OPEN | 40 | 90 | 150 |
| T4 | GOT edge of the TAIL of a PASS to the fall of OPEN | 40 | 90 | 400 |
| T5 | Device talks: lanes complete and steady before the STEP edge | 30 | - | - |
| T6 | Device lets go of all lanes before the first STEP edge of a pump message | 30 | - | - |
| T7 | DEAL rises before the STEP edge of the handover (and not before the GOT edge of the QUOTE's TAIL) | 20 | - | - |
| T8 | OPEN falls to: STEP low, DEAL low, all lanes let go by the device | 0 | 10 | 40 |
| T9 | OPEN low between two exchanges | 300 | - | none |
| P1 | Pump: STEP edge to GOT edge, except P2 | 40 | 80 | 240 |
| P2 | Pump: STEP edge to GOT edge for the HEAD of a QUOTE, SHUT or SLIP | 40 | 400 | 2000 |
| P3 | Pump: its symbol steady on the lanes (or, in the handover, lanes let go) before the GOT edge | 30 | 40 | - |
| P4 | Pump: OPEN falls to GOT low and lanes let go by the pump | 60 | 100 | 200 |

**Closing.** The device lowers OPEN. STEP, if it is high, and DEAL, if it is high, go low within T8 and not before OPEN falls. That change of STEP is not a step. A lane that the device still holds after the TAIL of its PASS may be let go at any time from that TAIL's GOT edge until the end of T8. GOT returns to 0 within P4 if it was high; this is not an acknowledgement.

OPEN stays high without a break from the start of the exchange until the closing. Nothing else changes on the device's wires. The pump waits up to 120,000 ticks for OPEN to rise after exchange k has been asked for, then gives up. The whole run must end within 1,200,000 ticks.

## 8. What the user gives and gets
There are 9 exchanges in a run. `transact` gets a dict with exactly these keys, all int:

| Key | Range | Meaning |
|---|---|---|
| `bay` | 0 to 63 | sent in ASK |
| `want` | 20 to 4095 | sent in ASK |
| `least` | 10 to want - 10 | smallest acceptable offer; never sent |
| `grade` | 1 to 14 | lowest acceptable grade; never sent |

`transact` returns after the exchange is closed, with a dict of exactly these keys. Numbers are plain ints as received, except `amount` and `reason`, which are the values the device sent.

| Case | Return value |
|---|---|
| SHUT received | `{"result": "shut", "wait": wait}` |
| PASS sent | `{"result": "passed", "reason": reason, "offer": offer, "grade": quoted grade}` |
| TAKE sent | `{"result": "taken", "amount": amount, "offer": offer, "grade": quoted grade, "lot": lot, "left": left}` |

## 9. A complete exchange
Given: `{"bay": 37, "want": 601, "least": 400, "grade": 5}`. The pump offers 450 of grade 9.

| Steps | Who talks | Symbols |
|---|---|---|
| - | | device raises OPEN |
| 1-14 | device, ASK | HEAD 1 1 1 2 1 2 1 1 2 0 0 1 TAIL |
| 15-27 | pump, QUOTE (offer 450, grade 9) | HEAD 1 2 0 0 3 1 0 1 2 3 3 TAIL |
| - | | 450 >= 400 and 9 >= 5: device raises DEAL |
| 28 | handover | no symbol, lanes end up free |
| 29-39 | device, TAKE (amount 450) | HEAD 2 2 0 0 3 1 0 0 1 TAIL |
| 40-58 | pump, SLIP (lot 40961, left 1234) | HEAD 3 1 0 0 0 0 0 2 2 2 0 1 3 0 1 3 2 TAIL |
| - | | device lowers OPEN, then DEAL (STEP is already 0 after 58 steps) |

Returned: `{"result": "taken", "amount": 450, "offer": 450, "grade": 9, "lot": 40961, "left": 1234}`.
