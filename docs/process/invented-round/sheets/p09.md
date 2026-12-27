# Cellarwalk: the link between an analyser and its reagent cartridge

## 1 Purpose
A laboratory analyser (the **peer**) holds an exchangeable cartridge (the **device**) with four wells of reagent, numbered 0 to 3. Over this link the analyser asks how much a well holds, asks permission to draw an amount, and leaves short stamps in the cartridge. The cartridge decides what may be drawn. Neither side has a bit rate: every step waits for the other side. The analyser may lose interest at any step, and the link then comes back to rest by itself.

## 2 Wires
All wires have one driver. Kinds are seen from the device.

| Wire | Kind | Driver | Idle | Meaning |
|---|---|---|---|---|
| HEEL | in | peer | 0 | the peer's step wire |
| XA, XB | in | peer | 0, 0 | the peer's lanes |
| TOE | out | device | 0 | the device's step wire |
| YA, YB | out | device | 0, 0 | the device's lanes |
| SLIP | out | device | 0 | the device has abandoned the exchange |
| RDY | out | device | 0 | the device is ready for the next exchange |

From the end of its setup the device keeps its outputs at the idle levels except where this sheet says otherwise.

## 3 Strides and digits
Information travels in **strides**. One stride carries one **digit**, 0 to 3.

- The sender sets its two lanes, then changes the level of its step wire. The receiver takes the lanes and then changes its own step wire to the same level. That completes the stride.
- In the **message** the peer is the sender: HEEL changes first, TOE follows. In the **reply** the device is the sender: TOE changes first, HEEL follows.
- Strides 1, 3, 5... use rising edges, strides 2, 4, 6... falling edges. Every complete message and every complete reply has an even number of strides, so both step wires end at 0.
- Lane changes without a change of the step wire mean nothing.

**Coding.** The lanes of a sender show a position on a ring of four:

| Position | 0 (rest) | 1 | 2 | 3 |
|---|---|---|---|---|
| lane A, lane B | 0, 0 | 1, 0 | 1, 1 | 0, 1 |

For each stride, `new position = (old position + digit + 1) mod 4`. The receiver finds `digit = (new position - old position - 1) mod 4`. Digit 3 leaves the lanes as they are. The old position for the first stride of each message and of each reply is 0.

**Numbers.** A number from 0 to 255 is sent as four digits, the **least significant digit first**: value = d0 + 4·d1 + 16·d2 + 64·d3.

There is no check field.

## 4 Messages (peer to device)
The first digit is the kind.

| Kind | Name | Digits | Strides | Reply |
|---|---|---|---|---|
| 0 | GAUGE | 0, well | 2 | 6 strides |
| 1 | DRAW | 1, well, amount (4 digits) | 6 | 10 strides |
| 2 | STAMP | 2, c, then c + 1 bytes of 4 digits each (c = 0 to 3) | 6, 10, 14 or 18 | none, ever |
| 3 | reserved | the rest is unknown | - | balk, see 7 |

## 5 Decision and replies (device to peer)
The device works from the exchange dict (section 9). For the well w that was named:
`free = max(0, stock[w] - floor)`; the well is sealed if bit w of `sealed` is 1 (bit 0 has the value 1).

**Verdict**, the first rule that applies:

| Rule | DRAW: verdict, granted | GAUGE: verdict |
|---|---|---|
| well is sealed | 3, 0 | 3 |
| DRAW: amount ≤ free; GAUGE: free > 0 | 0, amount | 0 |
| DRAW: free > 0 (and amount > free) | 1, free | - |
| otherwise | 2, 0 | 2 |

A DRAW of amount 0 from a well that is not sealed thus gets verdict 0, granted 0, even if free = 0. A sealed well gets verdict 3 for GAUGE and for DRAW, whatever its stock and the amount, even if free = 0 or the amount is 0.

- **Reply to GAUGE:** verdict, warmth, stock[w] (4 digits).
- **Reply to DRAW:** verdict, warmth, granted (4 digits), left (4 digits), with `left = stock[w] - granted`. The floor plays no part in `left`.

## 6 Times
In ticks (60 ticks = 1 microsecond), measured between edges on the wires.

**The device must keep:**

| | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| D1 | HEEL edge of a message stride | TOE edge that follows it (or SLIP rise, for a balk) | 0 | 60 | 240 |
| D2 | first HEEL edge of the exchange | RDY falls | 0 | 40 | 240 |
| D3 | last HEEL edge of the message | first TOE edge of the reply | - | 260 | **480** |
| D4 | last TOE edge of the message | first TOE edge of the reply | 40 | 200 | - |
| D5 | HEEL edge that follows a reply stride | TOE edge of the next reply stride | 40 | 100 | 300 |
| D6 | last change of YA or YB for a stride | TOE edge of that stride | 20 | 25 | - |
| D7 | HEEL edge that follows the last reply stride | YA and YB both 0 | 0 | 60 | 240 |
| D8 | last TOE edge, with no HEEL edge after it | SLIP rises (lapse) | 1080 | 1200 | 1320 |
| D9 | SLIP rises | TOE, YA and YB all 0 | 0 | 0 | 40 |
| D10 | the later of: SLIP rises; HEEL, XA and XB all 0 | SLIP falls | 100 | 200 | 300 |

After D6, YA and YB stay unchanged until HEEL has followed (or until SLIP rises). Each of them changes at most once for each reply stride, at most once in D7 and at most once in D9. The lanes for the first reply stride are set only after the last HEEL edge of the message.

**The peer keeps:**

| | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| P1 | RDY is high and the peer is free | first HEEL edge | 100 | 400 | any |
| P2 | XA, XB set | HEEL edge of that stride | 20 | 40 | 200 |
| P3 | TOE edge of a message stride | next HEEL edge of the message | 40 | 100 | 400 |
| P4 | last TOE edge of the message | XA and XB both 0 | 20 | 60 | 210 |
| P5 | TOE edge of a reply stride | HEEL edge that follows it | 40 | 100 | 400 |
| P6 | SLIP rises | HEEL, XA and XB each 0 | 40 | 150 | 410 |

XA and XB stay unchanged from P2 until TOE has followed. In P6 the wires that are not yet 0 fall in any order, each once.

## 7 What the device does
1. **Getting ready.** After `transact` is called and all values of the exchange are loaded, the device raises RDY. It must do so within 50,000 ticks after the call; then the peer gives up. The peer always makes the first edge. RDY stays high until the first HEEL edge and falls within D2. It stays low until `transact` has been called for the next exchange, and rises exactly once for each exchange.
2. **Message.** It follows every message stride with TOE within D1.
3. **GAUGE, DRAW.** After following the last stride it sends the reply (D3 to D6). After the last reply stride has been followed it brings YA and YB to rest (D7). TOE does not move again.
4. **STAMP.** It follows the last stride and then does nothing more on the wires.
5. **Balk.** If the first digit is 3, the device does **not** follow with TOE. It raises SLIP within D1 instead, and carries on as in 7.
6. **Lapse.** The peer may stop anywhere: after any message stride but the last, with XA and XB already set for the next stride or not, or by not following any one of the reply strides. When the device waits for a HEEL edge and none has come since its own last TOE edge, it raises SLIP at the time D8 and carries on as in 7. It has no time limit before the first HEEL edge of an exchange.
7. **After SLIP has risen** the device brings TOE, YA and YB to 0 (D9), waits until HEEL, XA and XB are all 0, and lowers SLIP (D10). If they were all 0 already, D10 counts from the rise of SLIP. HEEL edges while SLIP is high are not strides. Nothing of the abandoned exchange is sent again. The next exchange is a normal one, with all positions at 0.

SLIP rises in no other case.

## 8 End of an exchange
The exchange is over for the device with: the TOE edge that follows the last stride (STAMP); YA and YB at rest (reply complete); the fall of SLIP (balk, lapse). `transact` returns after that and does not wait for the next exchange. Any pause between exchanges is allowed. The peer starts every exchange, and every call of `transact` takes part in exactly one.

## 9 Exchange dict (given to `transact`)

| Key | Value |
|---|---|
| `"stock"` | list of 4 int, each 0 to 255: content of wells 0 to 3 |
| `"floor"` | int 0 to 255: amount that must stay in every well |
| `"sealed"` | int 0 to 15: bit w is 1 if well w is sealed |
| `"warmth"` | int 0 to 3: temperature class of the cartridge, sent in every reply |

The values hold for this exchange only. Nothing is carried over from earlier exchanges; a granted DRAW does not change the stock of a later one.

## 10 Return value of `transact`
A dict with exactly these keys:

| Case | Return value |
|---|---|
| GAUGE, reply complete | `{"end": "answered", "kind": 0, "well": w, "verdict": v}` |
| DRAW, reply complete | `{"end": "answered", "kind": 1, "well": w, "amount": a, "verdict": v, "granted": g}` |
| STAMP | `{"end": "stored", "kind": 2, "stamp": [bytes in the order received]}` |
| balk | `{"end": "balked"}` |
| lapse in the message | `{"end": "lapsed", "heard": n}`, n = message strides that the device followed (1 or more) |
| lapse in the reply | `{"end": "unheard", "kind": 0 or 1, "followed": n}`, n = reply strides that the peer followed (0 or more) |

`"amount"` is the amount asked for. All numbers are plain int.

## 11 A complete exchange
Dict: `{"stock": [200, 9, 90, 31], "floor": 30, "sealed": 8, "warmth": 1}`. The peer sends DRAW, well 2, amount 75.

75 = 3 + 4·2 + 16·0 + 64·1, so the message digits are 1, 2, 3, 2, 0, 1. Tick 0 is the first HEEL edge; all times are nominal.

| Message stride | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|
| digit | 1 | 2 | 3 | 2 | 0 | 1 |
| position | 2 | 1 | 1 | 0 | 1 | 3 |
| XA, XB | 1,1 | 1,0 | 1,0 | 0,0 | 1,0 | 0,1 |
| HEEL edge at | 0 rise | 160 fall | 320 rise | 480 fall | 640 rise | 800 fall |
| TOE edge at | 60 rise | 220 fall | 380 rise | 540 fall | 700 rise | 860 fall |

RDY falls at 40. XA and XB go to rest at 920.

Well 2 is not sealed; free = 90 - 30 = 60; 75 > 60, so the verdict is 1, granted 60, left 90 - 60 = 30. With 60 = 0 + 4·3 + 16·3 + 64·0 and 30 = 2 + 4·3 + 16·1 + 64·0 the reply is:

| Reply stride | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| digit | 1 | 1 | 0 | 3 | 3 | 0 | 2 | 3 | 1 | 0 |
| position | 2 | 0 | 1 | 1 | 1 | 2 | 1 | 1 | 3 | 0 |
| YA, YB | 1,1 | 0,0 | 1,0 | 1,0 | 1,0 | 1,1 | 1,0 | 1,0 | 0,1 | 0,0 |
| TOE edge at | 1060 rise | 1260 fall | 1460 rise | 1660 fall | 1860 rise | 2060 fall | 2260 rise | 2460 fall | 2660 rise | 2860 fall |
| HEEL edge at | 1160 rise | 1360 fall | 1560 rise | 1760 fall | 1960 rise | 2160 fall | 2360 rise | 2560 fall | 2760 rise | 2960 fall |

YA and YB are at rest already. `transact` returns
`{"end": "answered", "kind": 1, "well": 2, "amount": 75, "verdict": 1, "granted": 60}`.

Had the peer stopped after message stride 3 (TOE edge at 380, TOE and HEEL high, XA high), SLIP would rise at 1580 and TOE fall with it. The peer lowers HEEL and XA, say at 1730; SLIP falls at 1930, and `transact` returns `{"end": "lapsed", "heard": 3}`.
