# DRIPLINE: link between a greenhouse controller and a dosing cartridge

## 1. Purpose
A controller (the **peer**) talks to a cartridge that doses plant nutrient (the **device**). The controller reads values, orders doses and stores a label. The cartridge decides by itself whether a dose is allowed and says so at once. The controller starts every exchange. The cartridge supplies the clock, so that it sets its own pace.

One tick is 1/60 microsecond. All times are in ticks and are measured between edges on the wires.

## 2. Wires

| Name | Kind | Driven by | Idle | Use |
|---|---|---|---|---|
| `CALL` | in | peer | 0 | high while the peer has request cells to send |
| `BEAT` | out | device | 0 | clock, for both directions |
| `LANE` | bidir0 | both in turn | 0 (nobody drives it) | data |
| `RDY` | out | device | 0 | device is ready for the next exchange |

From the end of its setup on, the device keeps `BEAT` and `RDY` low and does not drive `LANE`, except as described below.

## 3. Course of an exchange
1. `transact` is called with the values of the exchange. When they are loaded and the device can react to `CALL`, it raises `RDY`. It must do so at most 50,000 ticks after the call of `transact` (T0), in every exchange; the peer waits that long. `RDY` then stays high until `CALL` rises.
2. The peer raises `CALL` (T1). The device lowers `RDY` (T2). `RDY` goes high again only after `transact` was called for the next exchange; after the last exchange it stays low.
3. The device starts to beat (T3). Each **cell** is one high level of `BEAT` followed by one low level, and carries one bit. In the request the peer drives `LANE`.
4. In the last request cell the peer lowers `CALL`, at the same moment at which it puts the last bit on `LANE`. **A request cell at whose falling `BEAT` edge `CALL` is low is the last one.** The device goes on beating, whatever it receives, until that cell, and then stops with `BEAT` low. The number of cells is thus set by `CALL` alone. A request has 1 to 60 cells, so it can be longer than any message of section 7; the device beats for all of them.
5. The peer lets go of `LANE` (T7). The device either replies (section 7) or stays silent.
6. Reply: the device drives `LANE` and beats once for each reply cell (T8 to T12), with no additional cell. Then it lets go of `LANE`, and the exchange is over. `CALL` stays low during the reply.
7. Silence: `BEAT` stays low and the device does not drive `LANE` until the next exchange. The exchange is over 100 ticks after the last falling edge of `BEAT`.

`transact` returns after the exchange is over. Any pause between exchanges is allowed, as long as a whole run of 12 exchanges, with all waits and pauses, is over within 1,200,000 ticks. (Everything apart from the waits for `RDY` and the pauses between exchanges takes less than 200,000 ticks.)

## 4. Times

| | From | To | Min | Nominal | Max | Kept by |
|---|---|---|---|---|---|---|
| T0 | `transact` is called | `RDY` rises | 0 | 1500 | 50,000 | device |
| T1 | `RDY` rises | `CALL` rises | 50 | 300 | 3000 | peer |
| T2 | `CALL` rises | `RDY` falls | 0 | 60 | 400 | device |
| T3 | `CALL` rises | first `BEAT` rise | 40 | 120 | 400 | device |
| T4 | `BEAT` rises | `BEAT` falls (every cell) | 36 | 42 | 48 | device |
| T5 | `BEAT` falls | next `BEAT` rise in the same message | 36 | 42 | 48 | device |
| T6 | `BEAT` rises | peer's bit is on `LANE` (and `CALL` falls, last cell) | 6 | 14 | 22 | peer |
| T7 | last `BEAT` fall of the request | peer lets go of `LANE` | 10 | 20 | 40 | peer |
| T8 | last `BEAT` fall of the request | first `BEAT` rise of the reply | 80 | 110 | 140 | device |
| T9 | last `BEAT` fall of the request | device begins to drive `LANE` | 60 | 110 | see T10 | device |
| T10 | device's bit is on `LANE` | `BEAT` falls in that cell | 16 | 42 | – | device |
| T11 | `BEAT` falls | device changes `LANE` | 10 | 42 | – | device |
| T12 | last `BEAT` fall of the reply | device lets go of `LANE` | 10 | 30 | 60 | device |

The peer starts to drive `LANE` with its first bit, not earlier, and holds each bit until it puts the next one on `LANE` (T6 of the next cell) or lets go (T7). The device drives `LANE` without interruption from T9 to T12. The receiver of a message takes each bit at the falling edge of `BEAT`.

T8 is the reply deadline.

## 5. Coding
Messages consist of **nibbles** (numbers of 4 bits). Each nibble is sent as five cells: its four bits, **most significant bit first**, then a **hinge**, which is the complement of the least significant bit, the bit just before it. A bit 1 is a high `LANE`.

Example: 6 is sent as 0 1 1 0 **1**; 9 is sent as 1 0 0 1 **0**.

A field of several nibbles is sent most significant nibble first.

## 6. Check rule
The check is a number W of 8 bits. For every nibble n of the message before the check field, in the order of sending:

    W = rotl3((W + n) mod 256) XOR 0x2D

`rotl3` rotates 8 bits left by three places: bits 7, 6, 5 become bits 2, 1, 0. Hinges do not enter into W.

- **Request:** W starts at 0xB4.
- **Reply:** W starts at the check value of the request that is being answered.

The final W is the check field (two nibbles, high nibble first).

Example, request nibbles 4 6 9 0 F A:

| n | W + n | after rotl3 | W |
|---|---|---|---|
| start | | | B4 |
| 4 | B8 | C5 | E8 |
| 6 | EE | 77 | 5A |
| 9 | 63 | 1B | 36 |
| 0 | 36 | B1 | 9C |
| F | AB | 5D | 70 |
| A | 7A | D3 | **FE** |

The check field is F E.

## 7. Messages

**Request:** `unit` (1 nibble), `kind` (1), `tag` (1), body, check (2).

| Kind | Code | Body | Cells in all |
|---|---|---|---|
| SENSE | 0x3 | channel (1 nibble) | 30 |
| DOSE | 0x6 | amount (3 nibbles, 0 to 4095) | 40 |
| MARK | 0xC | label (4 nibbles, 0 to 65535) | 45 |

`unit` is 0 to 14 for one cartridge and 15 for all cartridges. `tag` is any number from 0 to 15, chosen by the peer.

**Reply:** `status` (1 nibble), `tag` (1, copied from the request), body, check (2).

| Reply | Status | Body | Cells in all |
|---|---|---|---|
| DONE to SENSE | 0xA | the reading (3 nibbles) | 35 |
| DONE to DOSE | 0xA | `stock` minus amount (3 nibbles) | 35 |
| DONE to MARK | 0xA | none | 20 |
| REFUSED | 0x5 | reason (1 nibble) | 25 |

### What the device does
The device applies these rules in this order:

1. The request is **damaged** if the kind is none of the three, or the number of cells is not exactly the number for its kind, or any hinge is wrong, or the check field is wrong. The device stays silent. This includes requests that are too short to contain a kind, and requests with even one cell too many. It holds whatever `unit` says: a damaged request with the number of another cartridge, or with 15, is damaged and not foreign.
2. The request is **foreign** if `unit` is neither the device's own number nor 15. The device stays silent.
3. Otherwise the device decides:
   - SENSE: channel 0 reads `stock`, channel 1 reads `heat`, channel 2 reads `limit`: DONE. Channels 3 to 15: REFUSED, reason 1.
   - DOSE: if amount is greater than `limit`: REFUSED, reason 2. Otherwise, if amount is greater than `stock`: REFUSED, reason 3. Otherwise DONE. (An amount equal to `limit` or `stock` is allowed, and so is 0.)
   - MARK: always DONE.
4. If `unit` was the device's own number, it sends the reply. If `unit` was 15, it decides in the same way but **stays silent**, for all three kinds and for DONE as well as REFUSED.

After silence of any kind the device handles the next exchange as usual. Nothing is carried over from one exchange to the next: a dose does not change the `stock` of a later exchange, because each exchange brings its own values.

## 8. The exchange dict
All values are ints.

| Key | Range | Meaning |
|---|---|---|
| `"unit"` | 0 to 14 | the device's own number in this exchange |
| `"stock"` | 0 to 4095 | nutrient that is left |
| `"heat"` | 0 to 4095 | temperature reading |
| `"limit"` | 0 to 4095 | largest single dose |

All four may differ from exchange to exchange.

## 9. Return value of `transact`
Always a dict with exactly these five keys:

| Case | `"result"` | `"to"` | `"kind"` | `"tag"` | `"value"` |
|---|---|---|---|---|---|
| damaged | `"damaged"` | None | None | None | None |
| foreign | `"foreign"` | None | None | None | None |
| DONE | `"done"` | `"me"` or `"all"` | see below | tag (int) | see below |
| REFUSED | `"refused"` | `"me"` or `"all"` | see below | tag (int) | reason (int) |

- `"to"` is `"me"` if the request carried the device's own number and `"all"` if it carried 15.
- `"kind"` is `"SENSE"`, `"DOSE"` or `"MARK"`.
- `"value"` for DONE is an int: for SENSE the reading, for DOSE the **amount** of the request (not the stock that is left), for MARK the label.

## 10. A complete exchange
Exchange dict: `{"unit": 4, "stock": 1000, "heat": 291, "limit": 600}`. The peer orders a dose of 250 (0x0FA) with tag 9.

1. `RDY` rises; 300 ticks later `CALL` rises. `RDY` falls 60 ticks after that, and the first `BEAT` rise comes 120 ticks after the rise of `CALL`.
2. Request nibbles 4 6 9 0 F A F E, in 40 cells:
   `01001 01101 10010 00001 11110 10101 11110 11101`.
   `CALL` falls 14 ticks after the 40th rise of `BEAT`.
3. The peer lets go of `LANE` 20 ticks after the 40th fall of `BEAT`. The request is whole and for this unit; 250 is neither above 600 nor above 1000, so the dose is allowed, and 750 (0x2EE) will be left.
4. 110 ticks after the 40th fall, `BEAT` rises for the reply. Its nibbles before the check are A 9 2 E E. W starts at FE and becomes 6D, 9E, 28, 9C, 78. The reply is A 9 2 E E 7 8, in 35 cells:
   `10101 10010 00101 11101 11101 01110 10001`.
5. The device lets go of `LANE` 30 ticks after the last fall of `BEAT`.
6. `transact` returns `{"result": "done", "to": "me", "kind": "DOSE", "tag": 9, "value": 250}`.
