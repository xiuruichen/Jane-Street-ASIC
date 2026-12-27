# TAPSTER: ledger link between a bar controller and a tap head

## 1. Purpose
A **tap head** (the device) sits on four casks, taps 0 to 3. It knows how many millilitres each cask still holds, which taps are barred, and how warm the cellar is. The **bar controller** (the peer) asks for a level, asks for a pour, asks for the sum of several casks, or chalks a note on the head. The link is one to one. The peer starts every exchange and drives the clock throughout. One data wire is used by both sides in turn. The end of a message is marked by a long clock pulse, not by a length field or a select wire. Each reply is tied to its request through the check byte. At the end the peer states with a **receipt** whether it kept the reply.

All times are in ticks (60 ticks = 1 microsecond). All numbers are unsigned.

## 2. Wires

| name | kind | driven by | idle level | use |
|---|---|---|---|---|
| `RDY` | out | device only, always | 0 | 1 = ready for the next exchange, all its values loaded |
| `CK` | in | peer only | 0 | clock |
| `LINE` | bidir0 | peer and device in turn | 0 (rests at 0 while nobody drives it) | data |

After its setup the device holds `RDY` at 0 and does not drive `LINE`.

## 3. Coding
**Cell.** One cell carries one bit and is one *short* pulse of `CK`. A 1 is `LINE` high, a 0 is `LINE` low.

**Closing pulse.** One *long* pulse of `CK`. It carries no cell and ends a message. Pulses are told apart only by how long `CK` is high.

**Byte.** Each byte takes 9 cells: bits 0, 1, ... 7 (least significant first), then a **guard** bit. For byte number *i* of the message (the first byte is number 0, the check byte is counted too):
guard = (XOR of the eight bits) XOR (*i* mod 2).
So the nine cells hold an even number of ones when *i* is even, and an odd number when *i* is odd.

**Numbers of several bytes** are sent with the most significant byte first.

**Check byte.** It is the last byte of every message, and is the 8-bit cyclic code over all earlier bytes of that message. Guard bits are not included. Polynomial x^8+x^6+x^5+x+1. The register R has 8 bits and shifts right. For each byte in order of sending, and in it for each bit *b* from bit 0 to bit 7:
f = (R XOR b) AND 1; R = R >> 1; if f = 1 then R = R XOR 0xC6.
The check byte is R at the end, with no final change. Start values of R:

- request: 0x5A
- reply GARBLED: 0xA6
- every other reply: the check byte of the request that it answers

*Example.* Bytes 0x16 0x02 with start 0x5A: R is 0xB7 after the first byte and 0xD3 after the second, so the check byte is 0xD3. Bytes 0xF0 0x02 with start 0xA6: R is 0xB4, then 0xE6, so the check byte is 0xE6.

## 4. Request (peer to device)
Byte 0 is the head: bits 7..4 = **kind**, bits 3..0 = **ticket** (0 to 15, chosen by the peer). Then come the operands, then the check byte.

| kind | name | operands | bytes with head and check |
|---|---|---|---|
| 1 | LOOK | tap (1 byte) | 3 |
| 2 | POUR | tap (1 byte), amount in ml (2 bytes) | 5 |
| 4 | TALLY | mask (1 byte; bit n stands for tap n) | 3 |
| 7 | CHALK | note (2 bytes) | 4 |

The peer may also send damaged or impossible requests. Every request has 18 to 72 cells and then a closing pulse.

## 5. What the device decides
When the closing pulse has ended, the device goes through this list in order. **The first line that applies decides.** A request can have several faults at once; for example, one with a wrong number of cells and also a wrong guard bit gets reason 1.

| # | condition | reply |
|---|---|---|
| 1 | the number of cells is not a multiple of 9 | GARBLED, reason 1 |
| 2 | any guard bit is wrong | GARBLED, reason 2 |
| 3 | the check byte is wrong | GARBLED, reason 3 |
| 4 | the kind is not 1, 2, 4 or 7 | REFUSED, reason 1 |
| 5 | the number of bytes does not fit the kind | REFUSED, reason 2 |
| 6 | LOOK or POUR: tap above 3. POUR: amount 0. TALLY: mask 0 or above 15 | REFUSED, reason 3 |
| 7 | POUR: the tap is barred | REFUSED, reason 4 |
| 8 | POUR: amount greater than the stock of the tap | REFUSED, reason 5 |
| 9 | LOOK | LEVEL |
| 10 | POUR | POURED |
| 11 | TALLY | SUM |
| 12 | CHALK | **no reply at all** |

Barring matters only for POUR. A CHALK that is damaged or has the wrong number of bytes falls under lines 1 to 5 and **is** answered.

## 6. Reply (device to peer)
Byte 0: bits 7..4 = **code**, bits 3..0 = the ticket of the request (0 in GARBLED). Then the data, then the check byte.

| code | name | data | bytes with head and check |
|---|---|---|---|
| 0x9 | LEVEL | stock of the tap (2 bytes), warmth (1 byte) | 5 |
| 0xA | POURED | stock minus amount (2 bytes) | 4 |
| 0xB | SUM | sum of the stocks of all taps in the mask, barred or not (3 bytes) | 5 |
| 0xE | REFUSED | reason (1 byte) | 3 |
| 0xF | GARBLED | reason (1 byte) | 3 |

## 7. Course of an exchange, and times
1. The device raises `RDY`. The peer drives `LINE` with the first bit, then sends the cells of the request. After the last cell it lets `LINE` go and gives the closing pulse.
2. For CHALK (line 12) the exchange is over with the falling edge of this closing pulse. The device never drives `LINE` in it.
3. Otherwise the device takes `LINE` by driving it **high** (the **lift**). It does not drive `LINE` before the lift, and holds it high until the first rising edge of `CK` that follows.
4. The peer now clocks the reply. At each rising edge of `CK` the device puts the next bit on `LINE`, and holds it until the next rising edge. The first rising edge after the lift brings bit 0 of byte 0. The device drives `LINE` without a break from the lift to the rising edge of the closing pulse, zeros included. The peer reads each bit at the falling edge of `CK`.
5. After the last cell of the reply the peer gives a closing pulse. At its rising edge the device lets `LINE` go. Until it has let go, the level is of no importance.
6. During the same pulse the peer drives `LINE` with the **receipt**: 1 = reply kept, 0 = reply not kept. The device reads it at the falling edge of the closing pulse. With this edge the exchange is over. The receipt changes nothing but the return value.

**Times kept by the peer**

| time | from | to | min | nominal | max |
|---|---|---|---|---|---|
| start | `RDY` rises | first rise of `CK` | 200 | 600 | 2000 |
| lead | peer drives `LINE` with the first bit | first rise of `CK` | 40 | 80 | 160 |
| cell high | `CK` rises | `CK` falls (cell) | 44 | 48 | 56 |
| low | `CK` falls (cell) | next rise of `CK`, also before a closing pulse | 44 | 48 | 56 |
| closing high | `CK` rises | `CK` falls (closing pulse) | 120 | 140 | 160 |
| hold | `CK` falls (request cell) | `LINE` changes to the next bit, or is let go after the last cell | 20 | 24 | 28 |
| lift to clock | lift | first rise of `CK` | 80 | 120 | 200 |
| receipt on | closing pulse of the reply rises | peer drives `LINE` | 60 | 70 | 80 |
| receipt hold | closing pulse of the reply falls | peer lets `LINE` go | 20 | 24 | 28 |
| rest | last fall of `CK` of an exchange | first rise of `CK` of the next | 700 | - | - |

"Start" and "rest" both hold for every exchange, also when `RDY` rises during the rest: "start" always counts from the actual rise of `RDY`.

**Times kept by the device**

| time | from | to | min | nominal | max |
|---|---|---|---|---|---|
| reply | closing pulse of the request falls | lift | 40 | 200 | **480** (8 microseconds) |
| bit valid | `CK` rises (reply cell) | `LINE` has the new bit and no longer changes | 0 | 10 | 30 |
| let go | closing pulse of the reply rises | device no longer drives `LINE` | 0 | 10 | 30 |
| busy | first rise of `CK` of the exchange | `RDY` falls | 0 | 100 | 400 |
| ready | `transact` is called | `RDY` rises | 0 | - | 60,000 |

`RDY` rises once and falls once in each exchange. It does not fall before the first rise of `CK`. Once low, it stays low until the exchange is over **and** `transact` has been called for the next exchange. If a time "reply" or "ready" runs out, the peer gives up and the device has failed. The device never drives `LINE` except as described in steps 3 to 5.

## 8. The exchange dict
Each call of `transact` gets the values that hold for that exchange. Nothing is carried over from earlier exchanges: a POUR does not change the stock given for later ones.

| key | value |
|---|---|
| `"stock"` | list of 4 ints, each 0 to 65535: millilitres in taps 0, 1, 2, 3 |
| `"barred"` | int 0 to 15: bit n = 1 means that tap n is barred |
| `"warmth"` | int 0 to 255 |

## 9. The return value of `transact`
`transact` returns after the exchange is over. It always returns a dict with exactly these four keys:

| result of section 5 | `"event"` (str) | `"ticket"` | `"fields"` (list of int) | `"receipt"` |
|---|---|---|---|---|
| LEVEL | `"look"` | int 0 to 15 | `[tap]` | int 0 or 1 |
| POURED | `"pour"` | int 0 to 15 | `[tap, amount]` | int 0 or 1 |
| SUM | `"tally"` | int 0 to 15 | `[mask]` | int 0 or 1 |
| CHALK, no reply | `"chalk"` | int 0 to 15 | `[note]` | `None` |
| REFUSED | `"refused"` | int 0 to 15 | `[kind, reason]` | int 0 or 1 |
| GARBLED | `"garbled"` | `None` | `[reason]` | int 0 or 1 |

`kind` is the kind number as received. `note` and `amount` are 16-bit numbers.

## 10. A complete exchange
Dict: `{"stock": [820, 40000, 1500, 7], "barred": 2, "warmth": 45}`. The peer sends LOOK, ticket 6, tap 2.

Request bytes 0x16 0x02 0xD3. Cells in order of sending, the guard after the bar:

    0x16  0 1 1 0 1 0 0 0 | 1
    0x02  0 1 0 0 0 0 0 0 | 0
    0xD3  1 1 0 0 1 0 1 1 | 1

Then `LINE` is let go, and the closing pulse follows. With nominal times the device drives `LINE` high 200 ticks after the pulse has fallen, and 120 ticks later `CK` rises for the first reply cell. The stock is 1500 = 0x05DC and the warmth 45 = 0x2D. The check starts from 0xD3 and is 0x3C, 0xC1, 0x7A, 0xA7 after the four bytes. Reply bytes 0x96 0x05 0xDC 0x2D 0xA7:

    0x96  0 1 1 0 1 0 0 1 | 0
    0x05  1 0 1 0 0 0 0 0 | 1
    0xDC  0 0 1 1 1 0 1 1 | 1
    0x2D  1 0 1 1 0 1 0 0 | 1
    0xA7  1 1 1 0 0 1 0 1 | 1

At the rise of the closing pulse the device lets `LINE` go. 70 ticks after that rise the peer drives `LINE` high (receipt 1), and `CK` falls 140 ticks after the rise. `transact` returns
`{"event": "look", "ticket": 6, "fields": [2], "receipt": 1}`.
