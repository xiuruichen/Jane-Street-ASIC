# Emberline: kiln zone link

## Purpose
A kiln controller (**the device**, which you build) asks a zone head (**the peer**) for a few temperature readings. It judges the answer at once: it takes the readings, trips the zone because one is too high, or asks once more because the answer arrived damaged. The device starts every exchange and supplies the clock for both directions.

One tick is 1/60 microsecond. All times are in ticks, measured on the wires.

## Wires
| Name | Kind | Driven by | Idle | Use |
|---|---|---|---|---|
| CK | out | device | 0 | clock for both directions |
| T1, T0 | out | device | 0 | "tell" lanes, device to peer |
| HAVE | in | peer | 0 | the peer has (more of) a reply |
| S1, S0 | in | peer | 0 | "say" lanes, peer to device |

There is no ready wire. From the end of setup the device keeps its outputs at the idle level except where this sheet says otherwise.

## Digits and lane steps
Everything is sent as **digits** of two bits (0 to 3), one per clock pulse. A byte is 4 digits, **most significant digit first**. Bytes go in the order listed.

A digit is sent as a step of the lane pair, not as its level. The lane state is `s = 2*T1 + T0` (or `2*S1 + S0`). Every message starts from state 0. For digit q the sender moves the lanes to

    s_new = (s_old + q + 1) mod 4        so the receiver finds q = (s_new - s_old - 1) mod 4

Digit 3 therefore leaves the lanes unchanged.

## Check number
Every message ends with a 10-bit check number C, sent as 5 digits, most significant first. For message bytes b1, b2, b3, ...

    C = 1023 - ((START + 3*b1 + 5*b2 + 11*b3 + 13*b4 + 3*b5 + 5*b6 + ...) mod 1024)

The weights 3, 5, 11, 13 repeat in this order. START is **77** for a request. For every reply and every verdict, START is the **check number C of the request of the same exchange**. A reply that belongs to another request thus fails the check.

Example: request bytes 101, 41, 21. 77 + 303 + 205 + 231 = 816, so C = 1023 - 816 = 207, digits 0 3 0 3 3.

## Messages
**Request** (device, 17 digits): 3 bytes and the check number.
- b1 = 0x60 + zone
- b2 = 16*count + ticket
- b3 = soak

**Reply** (peer), one of:
- *Readings*: b1 = 0xA0 + count, then `count` bytes, one reading each, then the check number. That is 4*(count+1)+5 digits.
- *Refusal*: b1 = 0x50 + reason (reason 0 to 15), then the check number. That is 9 digits.

**Verdict** (device, 13 digits): 2 bytes and the check number.

| Verdict | b1 | b2 |
|---|---|---|
| TAKE | 0xC1 | the highest reading |
| TRIP | 0xC2 | position of the first reading above the ceiling, counted from 0 |
| AGAIN | 0xC4 | number of digits clocked in the damaged reply |
| VOID | 0xC8 | number of digits clocked in the damaged reply |

## Sending a request or a verdict
CK gives one long **opening pulse**, which carries no digit, and then one pulse for each digit. The peer reads T1, T0 at the rising edge of each digit pulse. T1 and T0 are 0 when the opening pulse begins. They may change only from a falling edge of CK of this message until 10 ticks before the next rising edge. After the last falling edge of the message they return to 0 within 40 ticks and stay there.

## Giving up: the closing pulse
If HAVE does not rise in time after the request or after AGAIN, the device gives up. It shows this with one **closing pulse** on CK, as long as an opening pulse. No digit follows, T1 and T0 stay 0, and the exchange is over at its falling edge. The peer then no longer raises HAVE for this exchange.

## Reading a reply
1. After the request (or after AGAIN) CK stays low until HAVE rises or the device gives up. The peer raises HAVE when its reply is ready.
2. The device then clocks the reply, one pulse per digit, with **no opening pulse**. T1 and T0 stay 0.
3. After each rising edge the peer moves S1, S0 to the state of the next digit. The first pulse brings the first digit.
4. With the last digit of its reply, the peer also lowers HAVE. HAVE low after a rising edge means: this digit was the last.
5. The device stops clocking after the first digit with HAVE low. It also stops after digit number 4*(count+1)+5, with `count` from its own request, even if HAVE is still high.
6. If HAVE was still high at that point, the peer lowers it after the rising edge of the opening pulse of the verdict.

## Times
| What | Min | Nominal | Max |
|---|---|---|---|
| Opening pulse and closing pulse, CK rise to fall | 84 | 96 | 108 |
| Digit pulse (either direction), CK rise to fall | 22 | 30 | 38 |
| CK low inside a message, fall to next rise (also after the opening pulse) | 22 | 30 | 38 |
| T lanes: falling edge of CK to change for the next digit | 0 | 6 | 10 before the next rise |
| T lanes: last falling edge of a message to both lanes 0 | 0 | 15 | 40 |
| Peer: last CK fall of request or AGAIN to HAVE rise | 200 | 900 | 2400 |
| HAVE still low: the same CK fall to CK rise of the closing pulse | 2500 | 3000 | 3500 |
| HAVE rise to first CK rise of the reply | 30 | 80 | 200 |
| Peer: CK rise to change of S lanes, and of HAVE at the last digit | 3 | 8 | 13 |
| Peer: last CK fall of a reply to S lanes back at 0 | 30 | 45 | 60 |
| **Last CK fall of a reply to CK rise of the verdict's opening pulse** | 40 | 90 | **140** |
| Peer: opening rise of the verdict to HAVE fall (rule 6 only) | 10 | 30 | 60 |
| Last CK fall of an exchange to first CK rise of the next | 100 | any | see below |

Between changes the peer holds S1, S0 and HAVE steady. The peer waits 100,000 ticks for the first CK edge after `transact` was called for an exchange, then gives up. The time between the end of an exchange and the next call of `transact` is not limited by this protocol.

## When a reply is good
A reply is **good** only if HAVE was low after its last digit, its check number is right, and it is either
- a readings reply whose b1 is exactly 0xA0 + the requested count, with exactly 4*(count+1)+5 digits, or
- a refusal with upper half of b1 equal to 5 and exactly 9 digits.

Every other reply is **damaged**, whatever the reason: wrong check number, too short, HAVE still high at the digit limit, wrong count, unknown b1. A wrong b1 alone makes a reply damaged, even if its length and its check number are right.

## What the device does
| Situation | On the wires | `status` |
|---|---|---|
| Good readings, none above the ceiling (equal is not above) | TAKE, end | `"take"` |
| Good readings, at least one above the ceiling | TRIP, end | `"trip"` |
| Good refusal | **no verdict**, CK stays low, end | `"refused"` |
| First damaged reply of the exchange | AGAIN, then wait for HAVE and read a new reply | (goes on) |
| Second damaged reply of the exchange | VOID, end | `"damaged"` |
| HAVE does not rise in time, after the request or after AGAIN | closing pulse, end | `"silent"` |

The second reply is judged by the same rules as the first, with the same START. It may be of another type than the first. The request is not sent again. After the end of an exchange CK, T1 and T0 stay idle until `transact` is called for the next exchange.

## Exchange dict
| Key | Range | Meaning |
|---|---|---|
| `zone` | 0 to 15 | zone asked |
| `ticket` | 0 to 15 | free number chosen by the user |
| `count` | 1 to 8 | readings wanted |
| `soak` | 0 to 255 | averaging time for the zone head |
| `ceiling` | 0 to 255 | highest allowed reading; never sent |

## Return value of `transact`
Always a dict with exactly these four keys:
- `"status"`: str, from the table above
- `"readings"`: list of int, all readings in the order received for `"take"` and `"trip"`; otherwise `[]`
- `"reason"`: int 0 to 15 for `"refused"`; otherwise `None`
- `"repeats"`: int, the number of AGAIN verdicts sent in this exchange (0 or 1)

`transact` returns after the exchange is over.

## A complete exchange
Dict: `{"zone": 5, "ticket": 9, "count": 2, "soak": 21, "ceiling": 150}`

1. Request, bytes 0x65 0x29 0x15, C = 207.
   Digits `1 2 1 1 | 0 2 2 1 | 0 1 1 1 | 0 3 0 3 3`
   T lane states `2 1 3 1 | 2 1 0 2 | 3 1 3 1 | 2 2 3 3 3`, then 0.
2. HAVE rises. The readings are 100 and 180, bytes 0xA2 0x64 0xB4.
   207 + 3*162 + 5*100 + 11*180 = 3173; mod 1024 = 101; C = 922.
   Digits `2 2 0 2 | 1 2 1 0 | 2 3 1 0 | 3 2 1 2 2`
   S lane states `3 2 3 2 | 0 3 1 2 | 1 1 3 0 | 0 3 1 0 3`. HAVE falls with the 17th digit.
3. 180 is above 150 and has position 1. The verdict is TRIP, bytes 0xC2 0x01.
   207 + 3*194 + 5*1 = 794; C = 229. It begins 40 to 140 ticks after the last CK fall of the reply.
   Digits `3 0 0 2 | 0 0 0 1 | 0 3 2 1 1`
   T lane states `0 1 2 1 | 2 3 0 2 | 3 3 2 0 2`, then 0.
4. Return: `{"status": "trip", "readings": [100, 180], "reason": None, "repeats": 0}`
