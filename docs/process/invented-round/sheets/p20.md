# HAGGLE: power bargaining on one wire

## 1. Purpose
A load controller (**the device**) wants power from a supply hub (**the hub**, the other side) that has a limited budget. The device asks for power, the hub offers an amount at a price, and the device takes or drops the offer at once by limits it was given beforehand. The hub seals a taken offer with its meter reading. Damaged messages are recognised and may be repeated once.

## 2. Wire

| name | kind | driven by | idle level |
|---|---|---|---|
| `LINE` | `od` (shared, pull-up) | both; each side only pulls it low or lets it go | high (nobody pulls) |

There is no other wire. The device lets go of `LINE` from the end of its setup, and pulls it low only inside its own messages.

## 3. Times
One tick is 1/60 microsecond.

| time | min | nominal | max | measured |
|---|---|---|---|---|
| position of each later edge of a message, boundary number m | 60·m − 8 | 60·m | 60·m + 8 | from the first falling edge of the same message to that edge; errors do not add up |
| hub answer | 120 | 300 | 600 | from the last rising edge of the device's message to the first falling edge of the hub's message |
| device reaction (TAKE, DROP, AGAIN) | 40 | 90 | 150 | from the last rising edge of the hub's message to the first falling edge of the device's message |

**Start of ASK.** This is not a range to choose from. The device starts ASK as soon as it can after the call of `transact` and adds no waiting time of its own. There is no minimum. Because the device's user may be slow, the hub waits up to 200,000 ticks from the call for the first falling edge of ASK, and then gives up. That is the hub's patience in a single exchange, not a time for the device to use up: a run has 12 exchanges, and the whole run, with all pauses, must be over within 1,200,000 ticks.

The first two rows are also what the hub keeps. The hub never starts an answer later than 600 ticks. If `LINE` has not fallen 700 ticks after the last rising edge of the device's message, the hub is **silent**; the device may wait somewhat longer before it decides so.

## 4. Coding
A message is a row of **cells** of 60 ticks each. `LINE` has one level throughout a cell (0 = low, 1 = high) and changes only at cell boundaries. Boundary m lies between cell m − 1 and cell m; cell 0 begins with the first falling edge.

| part | cells |
|---|---|
| start mark | `0 0 0 0 1 1` |
| bytes | 12 cells for each byte |
| tail | `0`, after which `LINE` is let go and stays high |

Each byte is cut into four pairs of bits. The **highest pair goes first** (bits 7-6, then 5-4, 3-2, 1-0). Each pair becomes a triplet of cells, sent from left to right:

| pair | 00 | 01 | 10 | 11 |
|---|---|---|---|---|
| triplet | `0 1 1` | `0 0 1` | `1 0 1` | `1 1 0` |

The triplets `000`, `010`, `100` and `111` are invalid. Example: byte 0x15 is `011 001 001 001`; byte 0x3C is `011 110 110 011`.

A message of 6 bytes has 79 cells (last rising edge at 4740 ticks nominal); a message of 4 bytes has 55 cells (3300 ticks).

## 5. Messages
Bytes are sent in the order shown, then the two check bytes C0 and C1. The first byte is the head: type in bits 7-4, tag in bits 3-0. The tag is the `tag` of the exchange in every message of both sides. 16-bit numbers go **low byte first**.

| message | type | from | byte 1 | byte 2 | byte 3 | total bytes with check |
|---|---|---|---|---|---|---|
| ASK | 0x1 | device | load | want | hold | 6 |
| TAKE | 0x2 | device | countersign | - | - | 4 |
| DROP | 0x4 | device | cause | - | - | 4 |
| AGAIN | 0x7 | device | stage | - | - | 4 |
| OFFER | 0x8 | hub | power | price | ticket | 6 |
| DENY | 0xB | hub | reason | retry, low | retry, high | 6 |
| SEAL | 0xD | hub | ticket | meter, low | meter, high | 6 |

- **countersign** = (ticket of the OFFER + load) mod 256.
- **cause**: 1 = power too small, 2 = price too high, 3 = both.
- **stage**: 1 = the answer to ASK is to be repeated, 2 = the answer to TAKE is to be repeated.
- power, price, ticket and reason are 0 to 255; retry and meter are 0 to 65535.
- Every message of the hub has 6 bytes, whatever its type.

## 6. Check rule
Write the bytes before the check as nibbles N0 to N7: N0 is the high nibble of the head, N1 its low nibble, N2 the high nibble of byte 1, and so on. In 4-byte messages N4 to N7 do not exist and count as 0. Bit 0 is the lowest bit of a nibble.

- **R** (8 bits): bit r is 1 if Nr has an even number of ones, else 0 (r = 0 to 7).
- **U** (4 bits): bit j is the XOR, over r = 0 to 7, of bit ((j + r) mod 4) of Nr.
- **D** (4 bits): bit j is the **inverted** XOR, over r = 0 to 7, of bit ((j − r) mod 4) of Nr.
- C0 = R. C1 = 16·U + D.

**Example.** ASK with tag 5, load 0x3C, want 0x64, hold 0x1E: bytes 15 3C 64 1E, nibbles 1 5 3 C 6 4 1 E.
Numbers of ones: 1 2 2 2 2 1 1 3, so R = 0001 1110 = 0x1E.
Contributions to U (bits 3 to 0, r = 0 to 7): 0001, 1010, 1100, 1001, 0110, 0010, 0100, 1101; XOR = 0011, so U = 3.
Contributions to D: 0001, 1010, 1100, 0110, 0110, 1000, 0100, 0111; XOR = 1100, inverted 0011, so D = 3.
Check bytes: 1E 33. A short message: AGAIN with tag 5 and stage 1 is 75 01 F6 FA.

## 7. The exchange
1. The device sends ASK as soon as it can after `transact` is called (section 3), and listens for an answer (stage 1).
2. It judges what it hears in this order:
   - **Silent** (section 3): the exchange is over, result `"silent"`.
   - **Damaged**: at least one triplet is invalid, or the check bytes do not fit. This comes before any look at the contents. If the device has not yet sent an AGAIN in this exchange, it sends AGAIN within the reaction time and listens again in the same stage; the hub then sends the message anew. If it has already sent an AGAIN in this exchange, in either stage, it sends nothing; the exchange is over, result `"damaged"`.
   - **Foreign**: undamaged, but the tag is not that of the exchange, or the type is not one that belongs to this stage (stage 1: OFFER or DENY; stage 2: SEAL), or in stage 2 the ticket is not that of the OFFER. The device sends nothing; the exchange is over, result `"foreign"`.
   - **DENY**: the device sends nothing; the exchange is over, result `"denied"`.
   - **OFFER**: it is good if power ≥ `floor` **and** price ≤ `limit`. If good, the device sends TAKE within the reaction time and listens for the SEAL (stage 2, judged by this same list). If not, it sends DROP within the reaction time; the exchange is over after the DROP, and the hub does not answer it. Result `"dropped"`.
   - **SEAL**: the device sends nothing; the exchange is over, result `"sealed"`.

Damage changes only the levels inside triplets. The start mark, the tail, the length and the edge times of a damaged message are always as in sections 3 and 4, so the reaction time counts from its last rising edge as usual.

Each exchange has exactly one ASK, at most one AGAIN, and at most one TAKE or DROP. The device sends nothing else, neither during nor between exchanges. `transact` returns after the exchange is over on the wire. Any pause between exchanges is allowed. Nothing is carried over from one exchange to the next.

## 8. The exchange dict
All values are plain ints.

| key | range | meaning |
|---|---|---|
| `tag` | 0 to 15 | tag of the exchange |
| `load` | 1 to 255 | number of the load |
| `want` | 1 to 255 | power asked for, in units of 0.5 W |
| `hold` | 0 to 255 | time it is wanted for, in seconds |
| `floor` | 1 to `want` | smallest power to accept (not sent) |
| `limit` | 0 to 254 | highest price to accept (not sent) |

## 9. Return value of `transact`
Always a dict with exactly these seven keys:

| key | value |
|---|---|
| `"result"` | str: `"sealed"`, `"dropped"`, `"denied"`, `"damaged"`, `"foreign"` or `"silent"` |
| `"again"` | int: number of AGAIN messages sent in this exchange, 0 or 1 |
| `"power"`, `"price"` | ints from the undamaged OFFER of stage 1 that was taken or dropped; None if there was none |
| `"meter"` | int from the SEAL if the result is `"sealed"`, else None |
| `"reason"`, `"retry"` | ints from the DENY if the result is `"denied"`, else None |

So if stage 2 ends silent, damaged or foreign, `power` and `price` are ints and `meter` is None. If stage 1 ends that way, all five are None. Contents of damaged and foreign messages are never returned.

## 10. One complete exchange
`transact` gets `{"tag": 5, "load": 60, "want": 100, "hold": 30, "floor": 60, "limit": 20}`.

| from | message | bytes (hex) | starts |
|---|---|---|---|
| device | ASK | 15 3C 64 1E 1E 33 | as soon as it can after the call |
| hub | OFFER: power 80, price 12, ticket 0xA7 | 85 50 0C A7 7E 50 | 120 to 600 ticks after the last rise of ASK |
| device | TAKE: 80 ≥ 60 and 12 ≤ 20; (0xA7 + 0x3C) mod 256 = 0xE3 | 25 E3 FA 55 | 40 to 150 ticks after the last rise of OFFER |
| hub | SEAL: ticket 0xA7, meter 0x1234 | D5 A7 34 12 16 27 | 120 to 600 ticks after the last rise of TAKE |

It returns `{"result": "sealed", "again": 0, "power": 80, "price": 12, "meter": 4660, "reason": None, "retry": None}`.
