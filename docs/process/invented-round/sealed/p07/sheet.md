# LARDER: a stepped two-way link for refill cartridges

## 1. Purpose
A dosing machine (the **peer**) holds a replaceable cartridge (the **device**) with three chambers of liquid. The machine asks how full a chamber is, asks for permission to draw liquid, or tells the cartridge something. The cartridge decides from its stock and its reserve, and answers. There is no clock rate: the peer requests every step on one wire and the device acknowledges it on another. Data travel as base-3 digits on two shared wires.

All times are in ticks (60 ticks = 1 microsecond).

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| `STEP` | in | peer | 0 | every edge, rising or falling, requests one step |
| `ECHO` | out | device | 0 | every edge acknowledges one step |
| `READY` | out | device | 0 | 1 = the device is ready for the next exchange |
| `A` | od | both, pull low only | 1 (pull-up) | data |
| `B` | od | both, pull low only | 1 (pull-up) | data |

From the end of its setup the device holds `ECHO` and `READY` at 0 and lets go of `A` and `B`, except as described below.

## 3. Digits and numbers
One step carries one digit (0, 1 or 2) or a blank:

| Meaning | `A` | `B` |
|---|---|---|
| digit 0 | 0 | 1 |
| digit 1 | 1 | 0 |
| digit 2 | 0 | 0 |
| blank | 1 | 1 |

A **number** (0 to 242) is five digits in base 3, **least significant digit first**. A **check** (0 to 26) is three digits in base 3, least significant digit first.

## 4. Steps of an exchange
Step n is the n-th edge of `STEP` in the exchange, followed by one edge of `ECHO`. Odd steps are rising edges and even steps are falling edges, on both wires. `ECHO` never changes except to acknowledge a step, once per step.

**Request, steps 1 to 10.** The peer puts a digit on `A` and `B`, then changes `STEP`. The digit stays until after the `ECHO` edge. Successive digits follow each other without a blank between them. The device does not pull `A` or `B` during these steps.

| Step | Field | Values |
|---|---|---|
| 1 | kind | 0 = LOOK, 1 = DRAW, 2 = TELL |
| 2 | slot | 0 to 2 |
| 3 to 7 | number | 0 to 242 |
| 8 to 10 | request check | 0 to 26 |

**Turn, step 11.** After the `ECHO` edge of step 10 the peer lets go of `A` and `B`, then changes `STEP`. This edge is the last edge of the request, and the reply deadline runs from it.

**After LOOK or DRAW: reply, steps 11 to 19.** In each of these steps, after the `STEP` edge, the device puts its next digit on `A` and `B` and then changes `ECHO`. The digit stays unchanged until the next `STEP` edge. The peer reads it at the `ECHO` edge. The peer does not pull `A` or `B`.

| Step | Field | Values |
|---|---|---|
| 11 | verdict | 0 to 2 |
| 12 to 16 | value | 0 to 242 |
| 17 to 19 | reply check | 0 to 26 |

Step 20 is the **farewell**: after the `STEP` edge the device lets go of `A` and `B`, then changes `ECHO`. The exchange is over.

**After TELL: no reply.** The device must not answer. It leaves `A` and `B` alone, acknowledges step 11 with `ECHO` only, and does the same in step 12, the farewell. The exchange is over after 12 steps.

Outside steps 11 to 20 of a LOOK or DRAW the device never pulls `A` or `B`.

## 5. Meaning of the messages
The device's user gives it `stock` (three numbers, one per chamber) and `reserve` before each exchange. They hold for that exchange only; the device does not subtract anything from one exchange to the next.

**LOOK** (slot = chamber, number = a mark to compare with). Value = `stock[slot]`. Verdict = 0 if the stock is greater than the mark, 1 if equal, 2 if smaller. The reserve plays no part.

**DRAW** (slot = chamber, number = amount wanted). Let free = `stock[slot]` - `reserve`, or 0 if that is negative.

| Case, first match counts | Verdict | Value |
|---|---|---|
| number <= free (also when number is 0) | 0, granted in full | number |
| free > 0 | 1, granted in part | free |
| free = 0 | 2, refused | 0 |

So a DRAW of 0 always gets verdict 0 and value 0, even when free = 0.

**TELL** (slot = grade: 0 information, 1 warning, 2 alarm; number = code). It is only handed to the device's user.

## 6. Check rule
The sum S is updated for each digit d in the order of sending: **S = (2 * S + d + 1) mod 27**. The check is **26 - S**.

- Request: S starts at **7** and runs over the 7 digits of kind, slot and number.
- Reply: S starts at **the final S of the request** (before it was subtracted from 26) and runs over the 6 digits of verdict and value.
- The check digits themselves never enter S.

**Example.** DRAW, slot 2, number 100. 100 = 1*1 + 0*3 + 2*9 + 0*27 + 1*81, so its digits are 1 0 2 0 1.
Digits 1, 2, 1, 0, 2, 0, 1 give S = 7 -> 16, 8, 18, 10, 23, 20, **15**. Check = 26 - 15 = 11 = 2*1 + 0*3 + 1*9, digits 2 0 1.
The reply is verdict 1, value 71 = 2*1 + 2*3 + 1*9 + 2*27 + 0*81, digits 2 2 1 2 0.
Digits 1, 2, 2, 1, 2, 0 give S = 15 -> 5, 13, 2, 6, 15, **4**. Check = 26 - 4 = 22 = 1*1 + 1*3 + 2*9, digits 1 1 2.

## 7. Times

Kept by the device:

| Time | Min | Nominal | Max |
|---|---|---|---|
| `STEP` edge to `ECHO` edge, every step except 11 | 0 | 60 | 240 |
| `STEP` edge to `ECHO` edge, step 11 (**reply deadline**, also after TELL) | 0 | 200 | 480 |
| `A` and `B` both settled (last edge on either) to `ECHO` edge, steps 11 to 20 | 30 | 40 | limited by the two rows above |
| First `STEP` edge of the exchange to falling edge of `READY` | 0 | 20 | 240 |

Kept by the peer:

| Time | Min | Nominal | Max |
|---|---|---|---|
| Rising edge of `READY` to first digit on `A` and `B` | 100 | 400 | 2000 |
| Digit put on `A` and `B` (step 11: both let go) to `STEP` edge, steps 1 to 11 | 30 | 50 | 120 |
| `ECHO` edge to next digit, or to letting go after step 10 | 20 | 50 | 200 |
| `ECHO` edge to next `STEP` edge, from step 11 on | 40 | 80 | 300 |

## 8. READY
`READY` rises only after `transact` was called for the exchange and all its values are loaded. It stays high until the first `STEP` edge, falls within the time above, and stays low until the next exchange is prepared in the same way. So it rises once and falls once per exchange. The peer starts nothing while `READY` is low, and waits for it without a limit of its own; but a run has eleven exchanges, and all of them together, pauses included, must be over within 1,190,000 ticks after the end of the device's setup.

## 9. Errors
There is no error handling. The peer sends only the messages above, always with the right check, never stops inside an exchange and keeps its times. The device need not verify the request check. No retry, error reply or time-out exists.

## 10. Exchange dict and return value
`transact` receives a dict with exactly these keys:

| Key | Value |
|---|---|
| `"stock"` | list of three ints, each 0 to 242; index = chamber |
| `"reserve"` | int, 0 to 242 |

It returns only after the farewell step is over, that is, not before the `ECHO` edge of step 20 (LOOK, DRAW) or step 12 (TELL). The result is a dict with exactly these keys:

| Key | After LOOK or DRAW | After TELL |
|---|---|---|
| `"kind"` | `"LOOK"` or `"DRAW"` (str) | `"TELL"` (str) |
| `"slot"` | slot received (int) | slot received (int) |
| `"number"` | number received (int) | number received (int) |
| `"verdict"` | verdict sent (int) | `None` |
| `"value"` | value sent (int) | `None` |

## 11. A complete exchange
Dict: `{"stock": [90, 180, 121], "reserve": 50}`. The peer sends DRAW, slot 2, number 100. Free = 121 - 50 = 71, so 71 is granted in part. `READY` rises, the peer waits and begins. Levels are those at the `ECHO` edge; `STEP` and `ECHO` show the level after their edge.

| Step | `STEP`, `ECHO` | Digit | `A` `B` | Pulled by | Field |
|---|---|---|---|---|---|
| 1 | 1 | 1 | 1 0 | peer | kind DRAW (`READY` falls) |
| 2 | 0 | 2 | 0 0 | peer | slot 2 |
| 3 | 1 | 1 | 1 0 | peer | number 100 |
| 4 | 0 | 0 | 0 1 | peer | |
| 5 | 1 | 2 | 0 0 | peer | |
| 6 | 0 | 0 | 0 1 | peer | |
| 7 | 1 | 1 | 1 0 | peer | |
| 8 | 0 | 2 | 0 0 | peer | request check 11 |
| 9 | 1 | 0 | 0 1 | peer | |
| 10 | 0 | 1 | 1 0 | peer | |
| 11 | 1 | 1 | 1 0 | device | verdict 1 |
| 12 | 0 | 2 | 0 0 | device | value 71 |
| 13 | 1 | 2 | 0 0 | device | |
| 14 | 0 | 1 | 1 0 | device | |
| 15 | 1 | 2 | 0 0 | device | |
| 16 | 0 | 0 | 0 1 | device | |
| 17 | 1 | 1 | 1 0 | device | reply check 22 |
| 18 | 0 | 1 | 1 0 | device | |
| 19 | 1 | 2 | 0 0 | device | |
| 20 | 0 | blank | 1 1 | nobody | farewell |

Returned: `{"kind": "DRAW", "slot": 2, "number": 100, "verdict": 1, "value": 71}`.
