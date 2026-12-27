# PINCER: order link between a dosing controller and a pump head

## 1 Purpose
A dosing controller (**the device**, which you build) gives orders to a pump head (**the head**). The head owns the clock, because it may only talk while its motor is quiet. Liquid moves only after the controller has read the head's answer and *sealed* the order, so a misread order never moves liquid. Each frame is sent from both ends at once: every clock beat carries one bit from the front and one from the back.

All times are in ticks (60 ticks = 1 microsecond). All numbers are decimal unless marked hex.

## 2 Wires

| Wire | Kind | Driven by | Idle | Use |
|---|---|---|---|---|
| CALL | out | device | 0 | 1 while a try is in progress |
| ORD | out | device | 0 | order bits, closing pulse |
| BEAT | in | head | 0 | clock |
| TELL | in | head | 0 | answer bits |

There is no ready wire. From the end of its setup on, the device holds CALL and ORD at 0 except where this sheet says otherwise.

## 3 Course of an exchange
An exchange carries one order and consists of one to three **tries**, numbered 0, 1, 2. Each try runs like this:

1. The device raises CALL.
2. The head sends 20 beats on BEAT. The device sends the **order** frame (40 bits) on ORD.
3. The head sends 16 beats on BEAT and the **answer** frame (32 bits) on TELL, or it stays silent (no beats at all).
4. The device closes the try (section 7) and lowers CALL.

CALL stays 1 from step 1 to step 4. A burst that the head has begun is always completed, and the head always sends the 20 beats of step 2.

## 4 Bits on the wires
A beat is BEAT high, then BEAT low. Each of these two halves carries one bit. A frame has N bits, numbered 0 to N-1 (N = 40 for an order, 32 for an answer). In beat j (j = 0 to N/2-1):

- the **high** half carries bit **j**,
- the **low** half carries bit **N-1-j**.

A 1 is a high level, a 0 is a low level.

**Order (device drives ORD).** The bit of a half is on ORD from at most 24 ticks after the BEAT edge that opens the half until the BEAT edge that closes it. ORD changes at most once in each half. The last low half has no closing edge: its bit stays for at least 60 ticks after the last BEAT fall, and ORD is back at 0 at most 120 ticks after that fall. ORD is 0 from the rise of CALL to the first rise of BEAT, and from the end of the order to the closing pulse.

**Answer (head drives TELL).** The bit of a half is on TELL from at most 20 ticks after the BEAT edge that opens the half until the BEAT edge that closes it. The last bit stays for at least 60 ticks after the last BEAT fall. TELL then returns to 0. TELL is 0 during the order.

## 5 Frames
Every field is sent with its most significant bit at the lowest bit number.

**Order, 40 bits**

| Bits | Field | Meaning |
|---|---|---|
| 0-1 | kind | 0 DOSE, 1 PRIME, 2 RINSE, 3 LEVEL (only asks for the content of the reservoir) |
| 2-3 | try | number of this try: 0, 1, 2 |
| 4-7 | head | number of the pump head |
| 8-21 | amount | in microlitres |
| 22-31 | rate | in microlitres per second |
| 32-39 | check | c0 to c7, c0 in bit 32 |

**Answer, 32 bits**

| Bits | Field | Meaning |
|---|---|---|
| 0-1 | verdict | 0 TAKEN, 1 BUSY, 2 GARBLED, 3 NEVER |
| 2-3 | try | the try that is answered |
| 4-7 | head | the head that is answered |
| 8-23 | value | see below |
| 24-31 | check | c0 to c7, c0 in bit 24 |

| Verdict | Meaning | value |
|---|---|---|
| TAKEN | the head can do it and waits for the seal | `left`: content of the reservoir after this order, 0 to 65535 |
| BUSY | not now, repeat later | `v`: length of the pause, 1 to 15 |
| GARBLED | the order was not understood | 0 |
| NEVER | final refusal | reason: 1 no such head, 2 amount not possible, 3 rate not possible, 4 head locked |

## 6 Check bits
The check covers all bits before it (P = 32 bits in an order, 24 in an answer). For bit i let r = i div 5 (whole part). Bit i belongs to exactly two groups:

- stair group (i + 2r) mod 5, and
- band group r mod 3.

c0 to c4 belong to stair groups 0 to 4. Each is chosen so that the number of ones in the group, its check bit included, is **even**.
c5 to c7 belong to band groups 0 to 2. Each is chosen so that the number of ones in the group, its check bit included, is **odd**.

**Example.** kind 0, try 0, head 5, amount 1300, rate 75. The ones are at bits 5, 7, 11, 13, 17, 19, 25, 28, 30, 31.

| Group | Ones at bits | Check bit |
|---|---|---|
| stair 0 | 11, 19, 25 | c0 = 1 |
| stair 1 | none | c1 = 0 |
| stair 2 | 5, 13, 30 | c2 = 1 |
| stair 3 | 17, 28, 31 | c3 = 1 |
| stair 4 | 7 | c4 = 1 |
| band 0 | 17, 19, 30, 31 | c5 = 1 |
| band 1 | 5, 7 | c6 = 1 |
| band 2 | 11, 13, 25, 28 | c7 = 1 |

Bits 0 to 39, written as hex with bit 0 first: `05 14 50 4B BF`. On ORD, as pairs (high half, low half) for beats 0 to 19:
`01 01 01 01 01 11 00 11 01 01 00 11 00 10 01 00 00 10 00 10`

## 7 What the device does with the answer
An answer is **usable** if all its check bits are right **and** its try and head equal those of the order just sent. This holds for every verdict: a BUSY, GARBLED or NEVER that is not usable is not obeyed either, and neither its verdict nor its value has any effect. The device takes the first line that applies:

| Case | Closing | Then |
|---|---|---|
| Usable, NEVER | none | exchange over, result "refused" |
| Usable, TAKEN, kind is LEVEL | SEAL | exchange over, result "sealed" (`floor` has no effect) |
| Usable, TAKEN, left >= floor | SEAL | exchange over, result "sealed" |
| Usable, TAKEN, left < floor | DROP | exchange over, result "low" |
| BUSY, GARBLED, not usable, or silence; try 0 or 1 | AGAIN | pause, then the next try |
| BUSY, GARBLED, not usable, or silence; try 2 | DROP | exchange over, result "failed" |

SEAL, AGAIN and DROP are single high pulses on ORD that differ in length. After the pulse the device lowers CALL. With closing "none", ORD stays 0 and the device only lowers CALL.

Every try counts, whatever its answer was, BUSY included. After try 2 there is never another try in the same exchange: a usable BUSY in try 2 gets DROP, its `v` has no effect, and the result is "failed".

A repeated order is the same order with the new try number and new check bits.

**Pause before the next try:** 600 + 200 x v ticks after a usable BUSY, and 600 ticks in all other cases, a BUSY that is not usable included.

**Silence:** no BEAT rise after the order. The head either starts its answer within the time in line D or does not answer this try at all.

## 8 Times

| | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| **Kept by the head** | | | | | |
| A | CALL rise | first BEAT rise of the order | 300 | 600 | 2000 |
| B | BEAT edge | next BEAT edge in the same burst | 60 | 72 | 90 |
| C | BEAT edge | TELL has the bit of this half | 2 | 8 | 20 |
| D | last BEAT fall of the order | first BEAT rise of the answer | 300 | 700 | 1500 |
| E | last BEAT fall of the answer | TELL back at 0 | 60 | 72 | 90 |
| **Kept by the device** | | | | | |
| F | BEAT edge | ORD has the bit of this half | 0 | - | 24 |
| G | last BEAT fall of the order | ORD back at 0, if the last bit was 1 | 60 | 90 | 120 |
| H | last BEAT fall of the answer | rise of the closing pulse, or CALL fall if there is no pulse | 100 | 200 | 420 |
| I | last BEAT fall of the order, when the head is silent | rise of the closing pulse | 2300 | 2400 | 2500 |
| J | rise of the closing pulse | its fall: SEAL | 100 | 120 | 140 |
| K | same | its fall: AGAIN | 210 | 240 | 270 |
| L | same | its fall: DROP | 320 | 360 | 400 |
| M | fall of the closing pulse | CALL fall | 40 | 60 | 80 |
| N | CALL fall | CALL rise of the next try in the same exchange | pause - 100 | pause | pause + 100 |
| O | CALL fall | CALL rise of the next exchange | 500 | - | - |
| P | `transact` called | CALL rise of try 0 | 0 | - | 100000 |

CALL does not rise for an exchange before `transact` was called for it. After 100000 ticks (line P) the head gives up. Lines O and P both hold.

## 9 The user's side
`transact` is called once for each exchange with a dict that has exactly these keys, all plain ints:

| Key | Range |
|---|---|
| `kind` | 0 to 3 |
| `head` | 0 to 15 |
| `amount` | 0 to 16383 (always 0 for LEVEL) |
| `rate` | 0 to 1023 (always 0 for LEVEL) |
| `floor` | 0 to 65535; not sent, only used in section 7 |

It must not return before the last CALL fall of the exchange, that is, not before the closing pulse (if there is one) is over and CALL is low. Returning at the moment of that fall is allowed. The return value is a dict with exactly the keys `result`, `tries` and `value`:

| `result` (str) | `tries` (int) | `value` |
|---|---|---|
| "sealed" | tries made, 1 to 3 | `left` from the last answer (int) |
| "low" | tries made, 1 to 3 | `left` from the last answer (int) |
| "refused" | tries made, 1 to 3 | reason from the last answer (int) |
| "failed" | 3 | None |

## 10 A complete exchange
`transact` is called with {"kind": 0, "head": 5, "amount": 1300, "rate": 75, "floor": 900}. Times are nominal; frames are in hex with bit 0 first.

1. CALL rises. 600 ticks later the 20 beats begin. Order, try 0: `05 14 50 4B BF`.
2. 700 ticks after the last BEAT fall the head answers `45 00 03 AB`: BUSY, try 0, head 5, v = 3.
3. 200 ticks after the last BEAT fall ORD rises for 240 ticks (AGAIN). 60 ticks after its fall CALL falls.
4. The pause is 600 + 200 x 3 = 1200 ticks. Then CALL rises again.
5. Order, try 1: `15 14 50 4B AB`.
6. The head answers `15 10 72 A4`: TAKEN, try 1, head 5, left = 4210.
7. 4210 >= 900, so ORD rises 200 ticks after the last BEAT fall for 120 ticks (SEAL). 60 ticks after its fall CALL falls.
8. `transact` returns {"result": "sealed", "tries": 2, "value": 4210}.
