# TALLYRUN: a one-wire stock link

## 1. Purpose
A dispensing controller (the **peer**) talks to a hopper of small parts (the **device**) over one shared wire. It asks how many parts are left, draws parts, reads the hopper's data page, sticks a label on it, or shouts a code that needs no answer. The peer starts every exchange. The device answers within a short deadline, also when a request is damaged or impossible.

All times are in ticks (60 ticks = 1 microsecond). All numbers are decimal unless they start with 0x.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| LINE | od (shared, pull-up) | both; each side only pulls it low or lets it go | 1 |
| RDY | out | device, always | 0 |

From the end of its setup on, the device keeps RDY low and lets LINE go, except as described below. It pulls LINE low only as part of a reply.

## 3. RDY and the start of an exchange
- After `transact` is called for an exchange and all its values are loaded, the device raises RDY, at most 50,000 ticks after the call.
- RDY stays high until the peer starts: the first falling edge of LINE. That edge comes at least 100 ticks after RDY rose (nominal 500, usually at most 1500, but the device waits as long as it takes).
- RDY goes low 0 to 300 ticks after that first falling edge. It stays low until `transact` has been called for the next exchange. So it rises once and falls once per exchange.
- A session has at most 12 exchanges. The last one must be over, and its `transact` must have returned, within 1,000,000 ticks after the end of the device's setup. This leaves room for the full 50,000 ticks before RDY in every exchange: they add up to at most 600,000 ticks, and the messages, reply delays and usual peer gaps of one exchange take less than 20,000 ticks. The rest is for the pauses between `transact` calls.

## 4. Coding: every run is a digit
A message is a **mark** (one long low) followed by **runs**. A run is the time between two neighbouring edges of LINE. Runs are alternately high, low, high, low, and so on. Each run, high or low, carries one digit of 2 bits, given by its length:

| Digit | 0 | 1 | 2 | 3 |
|---|---|---|---|---|
| Nominal length | 60 | 100 | 140 | 180 |

- A byte is 4 digits, **least significant digit first**: bits 1..0, then 3..2, 5..4, 7..6. In each digit the higher bit has the value 2.
- 16-bit numbers are sent **low byte first**.
- The first run after the mark is high. The number of runs is even, so the last run is low, and the message ends with the rising edge of LINE that ends this run. Then LINE stays high.

| Time | Measured | Min | Nominal | Max |
|---|---|---|---|---|
| Mark of a request (peer) | falling to rising edge | 380 | 400 | 420 |
| Mark of a reply (device) | falling to rising edge | 248 | 260 | 272 |
| Run with digit d, both sides | edge to next edge | 52 + 40d | 60 + 40d | 68 + 40d |
| Overlong low run (peer, damaged request) | falling to rising edge | 260 | 290 | 320 |
| Reply delay after a complete request | last rising edge of the request to first falling edge of the reply | 70 | 105 | 140 |
| Reply delay after a broken request (section 7) | last rising edge of the request to first falling edge of the reply | 380 | 420 | 460 |

## 5. Frame
Both directions: mark, HEAD, payload of n bytes, CHECK.

HEAD: bits 2..0 = kind, bits 5..3 = n (0 to 7), bits 7..6 = tag (0 to 3, chosen by the peer). n counts only the payload. A message therefore has 4 · (n + 2) runs after the mark. This holds for every kind, unknown ones too.

**CHECK.** Start with T = 90 for a request, T = 165 for a reply. For each byte b of HEAD and payload, in the order sent: T = (3 · T + b) mod 256. Then CHECK = 255 − T.

Example, request with the bytes 0x92 0x2C 0x01 (146, 44, 1):
3·90 + 146 = 416 → 160; 3·160 + 44 = 524 → 12; 3·12 + 1 = 37; CHECK = 255 − 37 = 218 = 0xDA.

## 6. Requests and replies
The values `stock`, `grade` and `page` are those given to `transact` for this exchange.

| Request | Kind | n | Payload | Good reply | Kind | n | Payload |
|---|---|---|---|---|---|---|---|
| ASK | 1 | 0 | none | STATUS | 1 | 3 | stock (16 bits), grade |
| DRAW | 2 | 2 | amount (16 bits) | GRANT | 2 | 2 | stock − amount (16 bits) |
| PEEK | 3 | 2 | first, count | DATA | 3 | count | page[first], page[first+1], ... (count bytes) |
| LABEL | 4 | 1 to 7 | label bytes | LABELLED | 4 | 1 | sum of the label bytes mod 256 |
| SHOUT | 5 | 1 | code | **no reply** | | | |

Two more replies exist:

| Reply | Kind | n | Payload |
|---|---|---|---|
| REFUSED | 6 | 1 | reason |
| FAULT | 7 | 1 | code |

All replies carry the tag of the request, except FAULT, whose tag is always 0.

## 7. What the device does with a request
**Broken requests.** The request is broken if one of these happens before all 4 · (n + 2) runs have arrived in order:
- *Overlong:* a low run after the mark is overlong (260 to 320 ticks). It is not a new mark. It can be any low run, the last one included. The rest of the request may follow completely, in part (it then stops after any later low run) or not at all, and its content does not matter. FAULT code **2** in all these cases.
- *Cut short:* LINE stays high for 300 ticks although runs are missing. This can happen after the mark or after any low run. FAULT code **3**.

A broken request ends when LINE has been high for 300 ticks without a break. If it had an overlong run, the code is 2, whatever else is wrong. The FAULT reply then starts 380 to 460 ticks after the last rising edge of the request.

**Complete requests.** The reply starts 70 to 140 ticks after the last rising edge. The first line that applies decides:
1. CHECK is wrong: FAULT code **1** (whatever the kind seems to be, SHOUT included).
2. Kind is 0, 6 or 7: REFUSED reason **1**.
3. n does not fit the kind (table in section 6): REFUSED reason **2** (SHOUT included).
4. DRAW with amount 0; or PEEK with count 0, count above 7, or first + count above 8 (sum not wrapped): REFUSED reason **3**.
5. DRAW with amount greater than stock: REFUSED reason **4**. An amount equal to stock is granted.
6. SHOUT: no reply. The device leaves LINE alone.
7. Otherwise the good reply of section 6.

The peer sends nothing else: no run lengths other than those in section 4, no surplus runs, one request per exchange, and nothing while the device replies. Every exchange stands alone; nothing is carried over from one to the next.

## 8. The user's side
`transact` gets a dict with exactly these keys:

| Key | Value |
|---|---|
| `"stock"` | int, 0 to 65535 |
| `"grade"` | int, 0 to 255 |
| `"page"` | list of 8 ints, each 0 to 255; page[0] is first |

It returns only after the exchange is over on the wires: after the last rising edge of the reply, or after the last rising edge of a SHOUT. A return while the reply is still being sent, or before it has begun, is wrong even if the reply and the returned value are right. It returns a dict with exactly the keys `"result"` (str), `"tag"` and `"value"`:

| Case | `"result"` | `"tag"` | `"value"` |
|---|---|---|---|
| STATUS sent | `"status"` | tag of the request | None |
| GRANT sent | `"grant"` | tag of the request | the amount (int) |
| DATA sent | `"data"` | tag of the request | [first, count] (list of 2 ints) |
| LABELLED sent | `"label"` | tag of the request | the label bytes in the order received (list of n ints) |
| SHOUT received | `"shout"` | tag of the request | the code (int) |
| REFUSED sent | `"refused"` | tag of the request | the reason (int, 1 to 4) |
| FAULT sent | `"fault"` | None | the code (int, 1 to 3) |

## 9. One complete exchange
`transact` gets `{"stock": 1000, "grade": 7, "page": [1, 2, 3, 4, 5, 6, 7, 8]}`. The peer sends DRAW with tag 2 and amount 300 (0x012C). HEAD = 2 + 8·2 + 64·2 = 146 = 0x92. Request bytes: 0x92 0x2C 0x01 0xDA. 700 parts (0x02BC) are left. Reply bytes: 0x92 0xBC 0x02 0x40.

CHECK of the reply: 3·165 + 146 = 641 → 129; 3·129 + 188 = 575 → 63; 3·63 + 2 = 191; 255 − 191 = 64 = 0x40.

With nominal times, counted from the first falling edge of LINE:

| Tick | Event |
|---|---|
| −500 | RDY rises |
| 0 | peer pulls LINE low: mark, 400 ticks |
| 0 to 300 | RDY falls |
| 400 | LINE rises; runs follow, beginning with a high one |
| | 0x92, digits 2 0 1 2: high 140, low 60, high 100, low 140 |
| | 0x2C, digits 0 3 2 0: high 60, low 180, high 140, low 60 |
| | 0x01, digits 1 0 0 0: high 100, low 60, high 60, low 60 |
| | 0xDA, digits 2 2 1 3: high 140, low 140, high 100, low 180 |
| 2120 | LINE rises: end of the request |
| 2225 | device pulls LINE low: mark, 260 ticks |
| 2485 | LINE rises; runs of the reply follow |
| | 0x92, digits 2 0 1 2: high 140, low 60, high 100, low 140 |
| | 0xBC, digits 0 3 3 2: high 60, low 180, high 180, low 140 |
| | 0x02, digits 2 0 0 0: high 140, low 60, high 60, low 60 |
| | 0x40, digits 0 0 0 1: high 60, low 60, high 60, low 100 |
| 4085 | LINE rises: end of the reply |

`transact` returns `{"result": "grant", "tag": 2, "value": 300}`.

For comparison, the whole FAULT reply with code 1 is 0x0F 0x01 0x04.
