# PLAIT: load-pin broadcast link for cranes

## 1. Purpose
A load pin in a crane hook (the **sender**) tells displays (the **device**) the load, the sway, the limits and short notes. The link is one way: the device only listens. Each display has a station number. The data travel on two wires, the strands. Every data symbol changes at least one strand; a symbol without change is a *knot*, which only marks the two ends of a frame.

One exchange is one frame. The sender starts it, once the device shows on RDY that it is ready.

## 2. Wires

| Name | Kind | Driven by | Idle | Meaning |
|---|---|---|---|---|
| CK | in | sender | 0 | clock; a symbol is valid at each rising edge |
| SA | in | sender | 0 | strand A |
| SB | in | sender | 0 | strand B |
| RDY | out | device | 0 | high: device is ready for the next frame |

## 3. Times
One tick is 1/60 µs.

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| start | RDY rises | first CK rise | 100 | 300 | 1000 |
| high | CK rises | CK falls | 40 | 60 | 100 |
| low inside a frame | CK falls | next CK rise | 40 | 60 | 240 |
| strand change | CK falls | SA, SB take the next pair | 8 | 14 | 20 |
| setup | SA, SB stable | CK rises | 20 | – | – |
| **RDY release** (device) | first CK rise of the frame | RDY falls | 0 | 60 | 300 |
| **end of frame** (device) | last CK fall | device takes the frame as over | 400 | 600 | none |

- SA and SB never change while CK is high.
- After the last falling edge of a frame CK stays low, and SA and SB return to 0 after 8 to 20 ticks. Strand changes without a CK edge are not symbols.
- A frame is over **only** when CK has stayed low for the "end of frame" time. Whatever the symbols were, every rising edge before that belongs to the same frame. A knot does not end the frame: if more symbols follow a closing knot, they belong to the frame and the frame is damaged.
- The sender always leaves CK low at the end, also in a damaged frame. No frame, damaged or not, has more than 90 rising edges or fewer than 5.

## 4. RDY
- RDY is low from the end of the device's setup.
- It goes high once in each exchange, only after `transact` was called for that exchange and its values are loaded. The sender waits for this without a time limit of its own.
- It stays high until the first rising edge of CK and falls within the "RDY release" time after that edge.
- It then stays low until `transact` is called for the next exchange. It never rises sooner than 400 ticks after the last falling edge of CK of the frame before.
- After the last exchange it stays low.
- A run has 12 exchanges. `transact` must have returned for the last one within 1,000,000 ticks after the end of the device's setup.

## 5. Symbols
The two strands have a position on a ring:

| Position | SA | SB |
|---|---|---|
| 0 | 0 | 0 |
| 1 | 1 | 0 |
| 2 | 1 | 1 |
| 3 | 0 | 1 |

At each rising edge of CK: `step = (position now − position at the previous rising edge) mod 4`. For the first rising edge of **every** frame the previous position is 0.

| Step | Symbol |
|---|---|
| 0 | knot |
| 1 | digit 0 |
| 2 | digit 1 |
| 3 | digit 2 |

Digits are base 3. Every field is sent with its **most significant digit first**. A byte (0 to 255) is sent as 6 digits, with weights 243, 81, 27, 9, 3, 1.

## 6. Frame

| Part | Digits | Content |
|---|---|---|
| opening | – | one knot (so the first pair is SA = 0, SB = 0) |
| kind | 2 | 0 to 8, see below |
| count | 2 | n = number of body bytes, 0 to 8 |
| to | 3 | 0 = all stations, 1 to 26 = one station |
| serial | 3 | 0 to 26; the sender adds 1 for each frame, 26 is followed by 0 |
| body | 6·n | n bytes |
| check | 12 | bytes U, then V |
| closing | – | one knot |

An intact frame has exactly 24 + 6·n symbols, knots included.

| Kind | Name | n | Body |
|---|---|---|---|
| 0 | alive | 0 | – |
| 1 | load | 3 | load, 16 bits, two's complement, **low byte first**, in 10 kg; then sway, 1 byte, 0 to 255, in 0.1 degree |
| 2 | limit | 4 | low limit, then high limit; each 16 bits unsigned, **low byte first**, in 10 kg |
| 3 | note | 1 to 8 | text, one ASCII character (32 to 126) per byte, first character first |
| 4 to 8 | not defined | 0 to 8 | any bytes |

## 7. Check
U and V are 8-bit registers. At the start of each frame U = 90 and V = 195. For every digit t of kind, count, to, serial and body, in the order sent:

1. U = (U + K) mod 256, with K = 29 for t = 0, K = 101 for t = 1, K = 197 for t = 2
2. V = (V rotated left by 3 bits) XOR U, using the new U
3. exchange U and V

Knots and the check digits themselves are not included. The final U and V are sent as the check, U first.

**Example 1.** Alive, to all, serial 5. Digits `00 00 000 012`. U, V after each digit (hexadecimal): 69 77, 3D 86, 6E 5A, 59 8B, 2A 76, F4 47, 2B 11, C0 48, 67 25, 05 2C. The check is 5, 44, sent as `000012 001122`.

**Example 2.** See section 10.

## 8. What the device decides
When the frame is over, the device applies these rules in this order.

1. The frame is **damaged** if any of these is true:
   - the first symbol is not a knot, the last symbol is not a knot, or there is a knot anywhere between them;
   - the number of symbols is not 24 + 6·n, with n from the count field;
   - a group of 6 digits in body or check has a value above 255;
   - the check received differs from the check calculated;
   - the kind is 0 to 3 and n is not allowed for this kind in section 6.
2. Otherwise, if `to` is neither 0 nor the device's own station, the frame is **for another station**.
3. Otherwise, if the kind is 4 to 8, the frame is **unknown**.
4. Otherwise it is a good frame of its kind.

A damaged frame is reported as damaged whatever its `to` and kind fields seem to say. A frame for another station gives the same result for every kind, 4 to 8 included. Frames of every kind may be sent to all stations. A damaged frame is never repaired and its fields are never reported. The device then goes on with the next exchange as usual. Nothing is ever sent back.

## 9. Interface to the user
Exchange dict: `{"station": s}`, with s an int from 1 to 26, the device's own station for this exchange. It may be different in each exchange.

`transact` returns after the frame is over, for every frame, good or damaged: never sooner than 400 ticks after the last falling edge of CK of the frame. All numbers are plain ints, and the dicts have exactly these keys:

| Case | Return value |
|---|---|
| damaged | `{"result": "damaged", "symbols": m}`, m = number of rising edges of CK in the frame |
| for another station | `None` |
| unknown | `{"result": "unknown", "to": a, "serial": q, "kind": c}`, c = 4 to 8 |
| alive | `{"result": "alive", "to": a, "serial": q}` |
| load | `{"result": "load", "to": a, "serial": q, "load": x, "sway": y}`, x = −32768 to 32767, y = 0 to 255 |
| limit | `{"result": "limit", "to": a, "serial": q, "low": x, "high": y}`, both 0 to 65535 |
| note | `{"result": "note", "to": a, "serial": q, "text": z}`, z = str of 1 to 8 characters |

`to` is the field as received: 0 or the own station. `serial` is the field as received, 0 to 26.

Example of the byte order: load −1234 is hexadecimal FB2E, so the body starts with bytes 46, 251.

## 10. A complete exchange
The user calls `transact` with `{"station": 7}`. The device raises RDY. About 300 ticks later the sender starts a note "A" to station 7, serial 5.

| Field | Value | Digits | Positions at the rising edges |
|---|---|---|---|
| opening | knot | – | 0 |
| kind | 3 | 1 0 | 2 3 |
| count | 1 | 0 1 | 0 2 |
| to | 7 | 0 2 1 | 3 2 0 |
| serial | 5 | 0 1 2 | 1 3 2 |
| body | 65 | 0 0 2 1 0 2 | 3 0 3 1 2 1 |
| check U | 147 | 0 1 2 1 1 0 | 2 0 3 1 3 0 |
| check V | 167 | 0 2 0 0 1 2 | 1 0 1 2 0 3 |
| closing | knot | – | 3 |

U, V after each of the 16 digits (hexadecimal): A1 BF, 43 BE, 95 60, F9 FA, C1 16, 36 86, AF 9B, 10 CC, 13 75, 73 D8, 56 90, F7 73, 27 BC, 69 8C, E2 86, 93 A7. So U = 147 and V = 167.

The device lowers RDY about 60 ticks after the first rising edge. The frame has 30 symbols = 24 + 6·1. After the 30th falling edge the strands return to 0 and CK stays low. About 600 ticks after that edge the frame is over, and `transact` returns `{"result": "note", "to": 7, "serial": 5, "text": "A"}`. RDY stays low until `transact` is called again and the device is ready.
