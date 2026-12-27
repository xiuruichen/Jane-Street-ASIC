# DOSELANE: link between a dosing console and a dosing head

## 1. Purpose
A **console** orders a **dosing head** to release amounts of liquid through one of eight valves, reads the head's gauges and sends it label texts. The head decides by itself, from its stock and its valve locks, whether a dose is granted, and answers at once. **You build the head (the device).** The console is the peer. There is exactly one head on the wires; the unit number in a message tells whether the message is meant for the head that is fitted.

All times are in ticks (60 ticks = 1 microsecond). All times are measured on the wires. Numbers starting with 0x are hexadecimal.

## 2. Wires

| Name | Kind | Driven by | Idle level | Use |
|---|---|---|---|---|
| CK | in | console, always | 0 | clock, for both directions |
| L0 | bidir1 | console, then head | 1 (nobody drives) | lane, low bit of the lane state |
| L1 | bidir1 | console, then head | 1 (nobody drives) | lane, high bit of the lane state |
| RDY | out | head, always | 0 | 1 = ready for the next message |
| ERR | out | head, always | 0 | pulse: the message was not usable |

The **lane state** is the number S = 2 × L1 + L0 (0 to 3). Undriven lanes have state 3. The two sides must never drive a lane at the same time.

From the end of its setup the head holds RDY and ERR at 0 and does not drive the lanes, except as described below.

## 3. Coding
A byte is sent as four **symbols** of two bits each, the most significant pair first (bits 7-6, 5-4, 3-2, 1-0). A symbol D (0 to 3) is sent as a step of the lane state:

    S_new = (S_old + D + 1) mod 4          D = (S_new - S_old - 1) mod 4

S_old is the state of the symbol before, without a restart between bytes. For the first symbol of a **message** (console to head) S_old = 3. For the first symbol of a **reply** (head to console) S_old = 0. There is one CK pulse for each symbol.

Two-byte numbers are sent low byte first.

## 4. Frames
Messages and replies have the same layout:

| Byte | Content |
|---|---|
| 0 | bits 7-4: unit; bits 3-0: kind |
| 1 | bits 7-4: tag; bits 3-0: count n of load bytes (0 to 8) |
| 2 to n+1 | load |
| n+2, n+3 | check bytes P, Q |

**Messages.** Unit 0 to 14 addresses one head, unit 15 is a notice to any head. The tag (0 to 15) is chosen freely by the console.

| Kind | Name | Load |
|---|---|---|
| 1 | DOSE | valve (1 byte, 0 to 7), amount (2 bytes, 1 to 65535); n = 3 |
| 2 | GAUGE | gauge index (1 byte, 0 to 3); n = 1 |
| 6 | LABEL | 1 to 8 bytes of any value |
| all others | unknown | 0 to 8 bytes of any value |

In a message whose check is right, unit 15 always comes with kind 6, and known kinds always have the load given here. In a message whose check is wrong, any byte except byte 1 may be wrong, so unit, kind and load mean nothing and need not fit together. Byte 1 is correct even then, so the length is always n + 4 bytes.

**Replies.** Unit is the head's own unit; the tag is the tag of the message.

| Kind | Name | Load |
|---|---|---|
| 8 | GRANT | stock left after the dose (2 bytes); n = 2 |
| 9 | VALUE | gauge index (1 byte), gauge value (2 bytes); n = 3 |
| 10 | ACK | none; n = 0 |
| 14 | REFUSE | reason (1 byte); n = 1 |

## 5. Check
P and Q are 8-bit numbers. Go through all bytes of the frame before the check bytes, in order; i is 1 for byte 0, 2 for byte 1 and so on. For each byte B:

    P = (P + B) mod 256
    P = P rotated left by 3 bits (within 8 bits)
    Q = ((Q XOR P) + i) mod 256

For a **message** start with P = 0xC3, Q = 0x5A. For a **reply** start with the P and Q that were received as the check bytes of the message it answers; i starts at 1 again. The results are sent as the check bytes, P first.

Example, message bytes 51 93 02 2C 01 (hexadecimal):

| i | B | P + B | P rotated | Q |
|---|---|---|---|---|
| start | | | C3 | 5A |
| 1 | 51 | 14 | A0 | FB |
| 2 | 93 | 33 | 99 | 64 |
| 3 | 02 | 9B | DC | BB |
| 4 | 2C | 08 | 40 | FF |
| 5 | 01 | 41 | 0A | FA |

The check bytes are 0A FA.

## 6. Course of an exchange

1. After `transact` is called and all values are loaded, the head sets RDY to 1. The console waits for this; it has no time limit of its own, but a whole run (12 exchanges) must be over within 1,000,000 ticks.
2. The console starts at least 200 ticks after RDY went high and at least 1500 ticks after the last CK edge of the exchange before. It drives the lanes with the first symbol, then sends CK pulses. The head takes each symbol at the **rising** edge of CK.
3. The head sets RDY to 0 after the first CK rise (T1). RDY stays 0 until the exchange is over **and** `transact` has been called for the next one. RDY must not go low before the first CK rise, and it rises and falls exactly once per exchange.
4. After the last CK fall of the message the console lets go of the lanes.
5. If the message is to be answered, the head **claims** the lanes: it drives both to 0 (state 0). This is the reply deadline (T2).
6. When both lanes are 0, the console sends one CK pulse for each symbol of the reply. The head puts each symbol on the lanes after the **rising** edge of CK (T3) and keeps it there until the next rising edge. It drives both lanes without a break from the claim to the end of the reply. The console takes the symbol at the falling edge.
7. After the last CK fall of the reply the head lets go of both lanes (T4). The console always clocks a reply to its end.

**Times that the head must keep**

| | From | To | min | nominal | max |
|---|---|---|---|---|---|
| T1 | first CK rise of the message | RDY falls | 0 | 100 | 400 |
| T2 | last CK fall of the message | head drives L0 and L1 to 0 (each lane) | 120 | 300 | 480 |
| T3 | CK rise in the reply | lanes show the new symbol; no lane changes at other times | 0 | 16 | 40 |
| T4 | last CK fall of the reply | head lets go of L0 and L1 (each lane) | 20 | 60 | 120 |
| T5 | last CK fall of a complete message with a wrong check | ERR rises | 120 | 300 | 480 |
| T6 | last CK fall of a message that was broken off | ERR rises | 600 | 750 | 900 |
| T7 | ERR rises | ERR falls | 180 | 240 | 300 |

**Times that the console keeps**

| From | To | min | nominal | max |
|---|---|---|---|---|
| first symbol on the lanes | first CK rise of the message | 40 | 80 | 150 |
| message: CK rise | CK fall | 50 | 60 | 80 |
| message: CK fall | next CK rise, inside a byte | 50 | 60 | 80 |
| message: CK fall after the 4th symbol of a byte | next CK rise | 100 | 150 | 200 |
| message: CK fall | next symbol on the lanes | 4 | 10 | 20 |
| last CK fall of the message, broken off or not | console lets go of the lanes | 20 | 40 | 60 |
| both lanes claimed | first CK rise of the reply | 100 | 200 | 300 |
| reply: CK rise | CK fall | 60 | 90 | 120 |
| reply: CK fall | next CK rise | 60 | 90 | 120 |

## 7. What the head does with a message
Take the first line that applies. Lines 1 and 2 hold for every message, whatever its unit and kind, also for unit 15 and for other units. Lines 3 and 4 come before any look at the kind.

| No. | Case | On the wires | event | tag | data |
|---|---|---|---|---|---|
| 1 | The message is broken off (see below) | ERR pulse (T6, T7), no reply | `"cut"` | None | [number of whole bytes received] |
| 2 | Check bytes wrong | ERR pulse (T5, T7), no reply | `"garbled"` | None | [] |
| 3 | Unit is 15 | nothing | `"notice"` | tag | [the load bytes in order] |
| 4 | Unit is not the head's own | nothing | `"foreign"` | None | [] |
| 5 | DOSE, valve locked | REFUSE, reason 1 | `"refused"` | tag | [1] |
| 6 | DOSE, amount greater than stock | REFUSE, reason 2 | `"refused"` | tag | [2] |
| 7 | DOSE otherwise (amount equal to stock included) | GRANT, stock - amount | `"dose"` | tag | [valve, amount, stock - amount] |
| 8 | GAUGE | VALUE, index and value of that gauge | `"gauge"` | tag | [index] |
| 9 | LABEL | ACK | `"label"` | tag | [the load bytes in order] |
| 10 | Unknown kind | REFUSE, reason 3 | `"refused"` | tag | [3] |

**Broken off.** The console sometimes stops in the middle of a message, after any symbol but the last. It completes the CK pulse of that symbol, so CK rests at 0, lets go of the lanes and sends nothing more in this exchange. A byte counts as whole when its 4th symbol was clocked. Symbols of an unfinished byte are dropped. The next message starts afresh, with S_old = 3 and byte 0.

"Nothing" and "no reply" mean that the head does not drive the lanes. ERR stays 0 in all cases without an ERR pulse in the table. An exchange is over with the last CK fall of the message (cases 3 and 4), with the fall of ERR (1 and 2), or when both lanes are let go (5 to 10).

## 8. The user's side
`transact` gets a dict with exactly these keys:

| Key | Value |
|---|---|
| `"unit"` | int 0 to 14: the head's own unit number |
| `"stock"` | int 0 to 65535: the stock |
| `"open"` | int 0 to 255: bit v (value 2^v) is 1 if valve v is open, 0 if it is locked |
| `"gauges"` | list of 4 ints, each 0 to 65535: the values of gauges 0 to 3 |

The values hold for this exchange only; a granted dose does not change the stock of later exchanges. One call is one exchange, whatever its case. `transact` returns after the exchange is over, always a dict with exactly the keys `"event"` (str), `"tag"` (int or None) and `"data"` (list of int), with the values of the table in section 7.

## 9. Complete example
`transact` gets `{"unit": 5, "stock": 1000, "open": 13, "gauges": [10, 20, 30, 40]}`. Valves 0, 2 and 3 are open. RDY goes to 1.

The console sends DOSE to unit 5, tag 9, valve 2, amount 300 (0x012C):

    bytes        51 93 02 2C 01 0A FA
    byte 51      symbols 1 1 0 1     lane states 1 3 0 2     (starting from 3)
    byte 93      symbols 2 1 0 3     lane states 1 3 0 0

RDY goes to 0 about 100 ticks after the first CK rise. After the last CK fall the console lets go of the lanes. The check is right, the unit is right, valve 2 is open and 300 is not more than 1000, so 700 (0x02BC) is left. About 300 ticks after the last CK fall the head drives both lanes to 0. The console clocks 24 symbols and the head sends GRANT:

    bytes        58 92 BC 02 8A 07
    byte 58      symbols 1 1 2 0     lane states 2 0 3 0     (starting from 0)
    byte 92      symbols 2 1 0 2     lane states 3 1 2 1

Check of the reply, starting from P = 0A, Q = FA: after 58: 13 EA; after 92: 2D C9; after BC: 4F 89; after 02: 8A 07.

About 60 ticks after the last CK fall the head lets go of the lanes. ERR stayed 0. `transact` returns

    {"event": "dose", "tag": 9, "data": [2, 300, 700]}
