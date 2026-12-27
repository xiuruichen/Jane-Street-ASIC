# Triptych head link

## 1 Purpose

A motion controller talks to up to 15 positioning heads (lens stages, valve stems) through three-channel signal isolators. Its three request wires run to all heads; each head has three reply wires of its own. There is no clock wire: every symbol is a change of the joint state of three wires. The controller can read a head, move it, halt it, and keep a few bytes in the head's notebook. **The device is one head.** The controller starts every exchange.

## 2 Wires

| name | kind | driven by | idle level |
|---|---|---|---|
| `ASK0` `ASK1` `ASK2` | in | controller | 0 at the start; later the level left by the last symbol |
| `SAY0` `SAY1` `SAY2` | out | device | 0 after setup; later the level left by the last symbol |
| `RDY` | out | device | 0 |

The wires do **not** return to 0 after a message. They rest where the last symbol left them, for as long as nothing is sent, also from one exchange to the next.

## 3 Symbols

A symbol flips one, two or three wires of a group. Its *flip pattern* is a number: 1 for wire 0, plus 2 for wire 1, plus 4 for wire 2. Only which wires change matters, not their levels. The coding is the same on ASK and SAY.

| symbol | digit 0 | digit 1 | digit 2 | digit 3 | OPEN | JOIN | CLOSE |
|---|---|---|---|---|---|---|---|
| flip pattern | 3 | 6 | 5 | 7 | 1 | 2 | 4 |
| wires that change | 0, 1 | 1, 2 | 0, 2 | 0, 1, 2 | 0 | 1 | 2 |

A byte is four digits of two bits each, **lowest two bits first**: bits 1..0, 3..2, 5..4, 7..6. Numbers of 16 bits are sent **low byte first**.

## 4 Message

Requests and replies have the same layout:

`OPEN`, header (2 bytes), `JOIN`, payload (`count` bytes, may be none), `JOIN`, check (2 bytes: P, then Q), `CLOSE`

| header | bits 7..4 | bits 3..0 |
|---|---|---|
| first byte | kind | head number: 0 to 14, or 15 = all heads (requests only) |
| second byte | count = number of payload bytes | tag, chosen by the controller |

With an empty payload the two JOINs follow each other directly. The count of an undamaged request is 0 to 9.

### Check
Two 8-bit values P and Q run over the header and payload bytes in the order sent. For each byte b:

1. P = (P xor b), rotated left by 3 bits (8-bit rotation)
2. Q = ((Q + P) mod 256), rotated left by 1 bit, using the new P

For a **request** they start at P = 0x5A, Q = 0xC3. For a **reply** they start at the final P and Q of the request that is being answered.

Example, request with the bytes 0x15, 0x09:

| b | P xor b | P | Q + P mod 256 | Q |
|---|---|---|---|---|
| start | | 0x5A | | 0xC3 |
| 0x15 | 0x4F | 0x7A | 0x3D | 0x7A |
| 0x09 | 0x73 | 0x9B | 0x15 | 0x2A |

The check bytes are 0x9B, 0x2A.

## 5 Times

All in ticks (60 ticks = 1 microsecond). The *start* of a symbol is its first edge.

| time | kept by | min | nominal | max |
|---|---|---|---|---|
| start of a symbol to start of the next one in the same message | both | 50 | 60 | 75 |
| first edge to last edge of one symbol | controller | 0 | 2 | 4 |
| first edge to last edge of one symbol | device | 0 | 0 | 6 |
| edge of the request's CLOSE to first edge of the reply | device | 40 | 95 | 150 |
| silence after which an unfinished message counts as broken off, from its last edge | device | 100 | 200 | 500 |
| last edge of a damaged or foreign message to first edge of the next message | controller | 600 | 900 | 1500 |
| `RDY` rising to first edge of the exchange | controller | 300 | 800 | no limit |
| first edge of the exchange to `RDY` falling | device | 0 | 100 | 400 |

Within one symbol each wire changes at most once.

## 6 The exchange

1. After setup `RDY` is low. Once `transact` has been called and its values are loaded, the device raises `RDY`. It stays high until the first edge on ASK, falls within the time above (whether that first message is good or not), and stays low until `transact` has been called for the next exchange. It rises exactly once per exchange.
2. The controller sends zero or more damaged or foreign messages and then exactly one **good** request. The device judges each message by the first rule that fits:
   - **Damaged:** anything that differs from the layout in section 4 (a missing, extra or misplaced symbol, a number of payload digits other than 4 x count, no CLOSE before the message broke off), or a wrong check. This holds whatever head number it carries. The device does not answer, changes nothing, adds 1 to `damaged`, and waits for the next message of the same exchange.
   - **Foreign:** undamaged, but the head number is neither the device's own nor 15. The device does not answer, changes nothing, adds 1 to `foreign`, and waits for the next message.
   - **Good:** everything else.
3. The device carries out the good request (section 7). If the head number was its own, it sends one reply. If it was 15, it does the same work but sends **no reply**.
4. The exchange is over with the CLOSE of the reply, or with the CLOSE of the good request if that went to all heads. `transact` returns after that.

Every message, damaged ones too, begins with OPEN, and OPEN occurs nowhere else. CLOSE occurs only as the last symbol of a message. A damaged message has at least 2 and at most 57 symbols and keeps the times of section 5. The controller sends nothing on ASK while a reply is due or running. SAY never changes except in a reply.

A run has 12 exchanges and must be finished within 1,200,000 ticks. Apart from that, the controller waits for `RDY` without limit.

## 7 Requests and replies

The notebook is 16 bytes, places 0 to 15. It is all 0 after setup and keeps its contents from one exchange to the next.

| kind | request payload | action | reply payload |
|---|---|---|---|
| 1 LOOK | none | none | position (2 bytes), temperature (1 byte, two's complement), flags (1 byte) |
| 2 MOVE | target (2 bytes), speed (1 byte) | none on the wires; the user gets the values | distance = absolute value of target - position (2 bytes) |
| 3 STORE | place (1 byte), then 1 to 8 bytes | writes the bytes to the notebook from `place` upwards | the byte that stood at `place` before (1 byte) |
| 4 FETCH | place (1 byte), size (1 byte) | none | `size` notebook bytes from `place` upwards |
| 5 HALT | none | none on the wires | position (2 bytes) |

The reply carries the device's own head number, the kind of the request, the tag of the request and its own count.

**Refusal.** A good request that cannot be carried out changes nothing. Its reply has kind 14 and a payload of one byte, the reason. The first reason that fits counts:

| reason | when |
|---|---|
| 1 | the kind is not 1 to 5, or the count does not fit the kind (LOOK 0, MOVE 3, STORE 2 to 9, FETCH 2, HALT 0) |
| 2 | MOVE: target < `low` or target > `high` (both limits themselves are allowed) |
| 3 | STORE: place + number of bytes to store > 16. FETCH: size is 0 or above 8, or place + size > 16 |

A refused request to all heads is not answered either.

## 8 Exchange dict

Given to `transact`, valid for that exchange only (all values, also the head number, may differ in the next one):

| key | value |
|---|---|
| `"head"` | int 0 to 14, the device's own head number |
| `"position"` | int 0 to 65535 |
| `"temperature"` | int -128 to 127 |
| `"flags"` | int 0 to 255 |
| `"low"`, `"high"` | int 1 to 30000, int 35000 to 65534: limits for MOVE |

## 9 Return value of `transact`

Always a dict with exactly these keys, about the good request that ended the exchange:

| key | value |
|---|---|
| `"kind"` | int 0 to 15, the kind received (also when refused, never 14 because of a refusal) |
| `"tag"` | int 0 to 15 |
| `"to_all"` | int 1 if the head number was 15, else 0 |
| `"data"` | list of int: all payload bytes of the request in the order received; `[]` if none |
| `"refused"` | int: 0 if carried out, else the reason 1, 2 or 3 (also for a request to all heads) |
| `"damaged"` | int: damaged messages in this exchange |
| `"foreign"` | int: foreign messages in this exchange |

## 10 A complete exchange

First exchange after setup. Dict: `{"head": 5, "position": 1000, "temperature": -5, "flags": 33, "low": 200, "high": 40000}`. The controller sends LOOK with tag 9. States are the levels of the group as a number (wire 0 = 1, wire 1 = 2, wire 2 = 4); both groups start at 0.

**Request**, bytes 15 09, check 9B 2A (hexadecimal), 20 symbols:

| part | flip patterns | states |
|---|---|---|
| OPEN | 1 | 1 |
| 15 | 6 6 6 3 | 7 1 7 4 |
| 09 | 6 5 3 3 | 2 7 4 7 |
| JOIN JOIN | 2 2 | 5 7 |
| 9B | 7 5 6 5 | 0 5 3 6 |
| 2A | 5 5 5 3 | 3 6 3 0 |
| CLOSE | 4 | 4 |

**Reply**, first edge 40 to 150 ticks after the CLOSE edge. Bytes 15 49, payload E8 03 FB 21. P and Q start at 9B, 2A and become, byte by byte: 74 3D, E9 4C, 08 A8, 58 00, 1D 3A, E1 36. Check E1 36. 36 symbols:

| part | flip patterns | states |
|---|---|---|
| OPEN | 1 | 1 |
| 15 | 6 6 6 3 | 7 1 7 4 |
| 49 | 6 5 3 6 | 2 7 4 2 |
| JOIN | 2 | 0 |
| E8 | 3 5 5 7 | 3 6 3 4 |
| 03 | 7 3 3 3 | 3 0 3 0 |
| FB | 7 5 7 7 | 7 2 5 2 |
| 21 | 6 3 5 3 | 4 7 2 1 |
| JOIN | 2 | 3 |
| E1 | 6 3 5 7 | 5 6 3 4 |
| 36 | 5 6 7 3 | 1 7 0 3 |
| CLOSE | 4 | 7 |

`transact` returns `{"kind": 1, "tag": 9, "to_all": 0, "data": [], "refused": 0, "damaged": 0, "foreign": 0}`. ASK rests at state 4 and SAY at state 7 until the next exchange.
