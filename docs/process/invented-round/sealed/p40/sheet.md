# TARN: a ring-stepped link for dosing heads

**Purpose.** A controller (the *peer*) supervises a dosing head (the *device*) with four wells of liquid. It asks for the state and the fill levels, orders doses, and labels wells. The head checks each request, decides at once whether a dose is possible, and replies. There is no clock wire: every symbol is a change of the common state of three wires.

All times are in ticks (60 ticks = 1 microsecond). `0x` marks hexadecimal numbers.

## 1. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| A0, A1, A2 | in | peer | 0 | requests |
| B0, B1, B2 | out | device | 0 | replies |
| RDY | out | device | 0 | device is ready for the next request |

From the end of its setup the device keeps B0, B1, B2 and RDY at 0 except as described below.

## 2. Steps on the ring

The three wires of one direction (A or B) together have one of eight states. The states are arranged in a ring:

| Position | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| wire 2, wire 1, wire 0 | 000 | 001 | 011 | 010 | 110 | 111 | 101 | 100 |

Position 0 is **rest**. A symbol is one **step**: the wires go from their position p to position (p + n) mod 8, where the advance n is 1 to 7:

| Advance | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|
| Symbol | digit 0 | digit 1 | digit 2 | digit 3 | FENCE | OPEN | CLOSE |

A digit carries two bits. A byte is four digits, most significant pair of bits first. Numbers of 16 bits are sent high byte first.

One, two or three wires change in a step. They need not change at exactly the same moment (see "spread" in section 4). Only the state after all of them have changed counts. In each step a wire changes at most once.

## 3. Frame and check

Requests and replies have the same frame:

`OPEN, message (1 to 10 bytes = 4 to 40 digits), FENCE, check (6 digits), CLOSE`

A frame begins at rest. After CLOSE the wires stay where they are for a while and then go to rest in one move, the **homing**. Homing is not a symbol. If CLOSE happens to end at position 0, there is no homing and no further change.

**Check.** The message bytes are m[0], m[1], ... in the order sent. Bit 7 is the most significant bit. There are twelve parity bits:

- D[j], for j = 0 to 7, is the XOR, over all bytes i of the message, of bit (j + 3·i) mod 8 of m[i]. (This is the XOR of all bytes, each rotated right by 3·i places.)
- R[r], for r = 0 to 3, is 1 XOR the parity of all bits of all bytes m[i] with i mod 4 = r. The parity is 1 if the number of ones is odd. If there is no such byte, R[r] = 1.

They are sent in the order D7 D6 | D5 D4 | D3 D2 | D1 D0 | R3 R2 | R1 R0, each pair as one digit with the first named bit as the more significant one.

*Example:* message `6B 03 E8 28`. The rotated bytes are 6B, 60, A3, 14; their XOR is D = 0xBC. The bytes have 5, 2, 4 and 2 ones, so R0 = 0, R1 = 1, R2 = 1, R3 = 1. The check bits are 10 11 11 00 11 10, the check digits 2 3 3 0 3 2.

## 4. Times

"First edge" and "last edge" of a step are the first and last wire change that belong to it.

| What | Measured | Min | Nominal | Max |
|---|---|---|---|---|
| **Peer** | | | | |
| start of request | RDY rises, to first edge of the first step | 200 | 600 | 2500 |
| step length | first edge of a step to first edge of the next | 56 | 64 | 80 |
| spread | first edge to last edge of the same step or homing | 0 | 2 | 4 |
| homing after a reply | last edge on the B wires to first edge of homing | 200 | 300 | 400 |
| homing when there is no reply | end of request to first edge of homing | 200 | 300 | 400 |
| **Device** | | | | |
| RDY goes low | first edge of the request to the fall of RDY | 0 | 60 | 200 |
| reply | end of request to first edge of the reply's OPEN | 40 | 95 | 150 |
| step length | first edge of a step to first edge of the next | 48 | 60 | 72 |
| spread | first edge to last edge of the same step or homing | 0 | 0 | 8 |
| homing | first edge of CLOSE to first edge of homing | 100 | 120 | 140 |

**End of request:**
- If the request has a CLOSE, its end is the last edge of the first CLOSE step. The peer sends no step after it.
- If no A wire changes for 200 ticks after the last edge of a step and there was no CLOSE, the request is **cut**. Its end is then the moment 200 ticks after that last edge. The peer leaves the A wires where they are until its homing.

## 5. Course of an exchange

1. The peer starts every exchange. The device raises RDY for exchange k only after `transact` was called for it and all its values are loaded, and only while the A wires and the B wires are at rest.
2. The peer sends one request. Any first change of the A wires begins the request, whatever symbol it is. RDY goes low as in section 4, not before the request begins, and stays low until the next exchange is prepared.
3. The device sends exactly one reply, or none after a valid LABEL. The B wires do not move before the end of the request, nor at any time outside a reply and its homing.
4. The peer's homing follows (if its wires are not at rest already). The device ignores it.
5. The exchange is over when the reply and its homing (if any) are done and the A wires are at rest. `transact` returns after that. The device may take up to 80,000 ticks between the end of an exchange and the next rise of RDY.

A run has 12 exchanges.

## 6. Requests

The first byte of every message is the **head**: bits 7-5 = kind, bits 4-3 = well (0 to 3), bits 2-0 = tag (0 to 7, chosen by the peer).

| Kind | Name | Bytes after the head | Valid if |
|---|---|---|---|
| 1 | SURVEY | none | well bits are 0 |
| 2 | GAUGE | none | always |
| 3 | DOSE | amount (2 bytes), rate (1 byte) | amount and rate are both not 0 |
| 4 | LABEL | text, 1 to 8 bytes of any value | always |

The kinds 0, 5, 6 and 7 are unknown as requests.

The device examines a request in this order. The first line that applies decides:

| Reason | Name | Case |
|---|---|---|
| 1 | CUT | the request was cut (section 4), whatever came before |
| 2 | SHAPE | it ended with CLOSE, but the symbols are not exactly OPEN, 4·n digits with n = 1 to 10, FENCE, 6 digits, CLOSE |
| 3 | CHECK | the check digits do not fit the message |
| 4 | UNKNOWN | the kind is 0, 5, 6 or 7 |
| 5 | FORM | wrong number of bytes for the kind, or the condition "valid if" is not met |
| 6 | OVER | DOSE with amount > `cap` |
| 7 | DRY | DOSE with amount > `levels[well]` |
| - | | none of these: the request is accepted |

## 7. Replies

| Case | Reply message |
|---|---|
| SURVEY accepted | head of the request, `state` (1 byte), `levels[0]`, `levels[1]`, `levels[2]`, `levels[3]` (2 bytes each) |
| GAUGE accepted | head of the request, `levels[well]` (2 bytes) |
| DOSE accepted | head of the request, `levels[well]` - amount (2 bytes) |
| LABEL accepted | **no reply** |
| reasons 1, 2, 3 | 0xE0, reason (1 byte) |
| reasons 4, 5 | 0xE0 + tag of the request, reason (1 byte) |
| reasons 6, 7 | 0xE0 + tag of the request, reason (1 byte), the smaller of `cap` and `levels[well]` (2 bytes) |

A LABEL that falls under reasons 1, 2, 3 or 5 is answered like any other faulty request.

## 8. Values for `transact`

The exchange dict has these keys. They hold for this exchange only; a dose does not change the levels of later exchanges.

| Key | Value |
|---|---|
| `"state"` | int, 0 to 255 |
| `"levels"` | list of four ints, each 0 to 65535 |
| `"cap"` | int, 1 to 65535 |

`transact` returns a dict with exactly these keys. All values are plain ints except `"result"` (str) and `"text"` (list of ints).

| Case | Return value |
|---|---|
| SURVEY accepted | `{"result": "survey", "tag": tag}` |
| GAUGE accepted | `{"result": "gauge", "tag": tag, "well": well}` |
| DOSE accepted | `{"result": "dose", "tag": tag, "well": well, "amount": amount, "rate": rate}` |
| LABEL accepted | `{"result": "label", "tag": tag, "well": well, "text": [bytes in the order received]}` |
| reasons 6, 7 | `{"result": "refused", "reason": reason, "tag": tag, "well": well, "amount": amount, "rate": rate}` |
| reasons 1 to 5 | `{"result": "fault", "reason": reason}` |

## 9. A complete exchange

Exchange dict: `{"state": 7, "levels": [300, 5000, 20, 41000], "cap": 1200}`.

The device raises RDY. The peer orders a DOSE from well 1 with tag 3, amount 1000 (0x03E8) and rate 40 (0x28). The head is 011 01 011 = 0x6B, the message `6B 03 E8 28`.

| Request part | Digits | Advances | Positions of the A wires |
|---|---|---|---|
| OPEN | | 6 | 6 |
| 6B | 1 2 2 3 | 2 3 3 4 | 0 3 6 2 |
| 03 | 0 0 0 3 | 1 1 1 4 | 3 4 5 1 |
| E8 | 3 2 2 0 | 4 3 3 1 | 5 0 3 4 |
| 28 | 0 2 2 0 | 1 3 3 1 | 5 0 3 4 |
| FENCE | | 5 | 1 |
| check | 2 3 3 0 3 2 | 3 4 4 1 4 3 | 4 0 4 5 1 4 |
| CLOSE | | 7 | 3 |

RDY goes low about 60 ticks after the first edge. The A wires stay at position 3 (A2 A1 A0 = 010). 1000 is neither above 1200 nor above 5000, so the dose is accepted; 4000 (0x0FA0) remain. The reply begins about 95 ticks after the last edge of CLOSE. Its message is `6B 0F A0`, with D = 6B xor E1 xor 82 = 0x08 and R3..R0 = 1110:

| Reply part | Digits | Advances | Positions of the B wires |
|---|---|---|---|
| OPEN | | 6 | 6 |
| 6B | 1 2 2 3 | 2 3 3 4 | 0 3 6 2 |
| 0F | 0 0 3 3 | 1 1 4 4 | 3 4 0 4 |
| A0 | 2 2 0 0 | 3 3 1 1 | 7 2 3 4 |
| FENCE | | 5 | 1 |
| check | 0 0 2 0 3 2 | 1 1 3 1 4 3 | 2 3 6 7 3 6 |
| CLOSE | | 7 | 5 |

About 120 ticks after CLOSE the B wires go from position 5 (111) to rest (000). About 300 ticks later the A wires go to rest too, and the exchange is over. `transact` returns
`{"result": "dose", "tag": 3, "well": 1, "amount": 1000, "rate": 40}`.
