# CISTERN: a one-wire stock ledger for reagent cartridges

A laboratory dispenser (the **controller**) talks to a reagent cartridge (the **device**, which you build). The cartridge knows how much liquid it holds. The controller asks to draw liquid or reports a refill; the cartridge decides how much is allowed and answers at once. The ledger changes only when the controller has confirmed the answer with a **nod**.

One tick is 1/60 microsecond. All times are in ticks. Times are measured between edges on the wire.

## 1. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `LINE` | `od` (shared, pull-up) | both sides, which only pull it low or let it go | 1 |
| `RDY` | `out` | the device only | 0 |

The device pulls `LINE` low only as part of a reply (section 5), and at no other time.

**RDY.** The device raises `RDY` when `transact` has been called for an exchange, all values are loaded and it is listening. The controller starts 100 to 600 ticks (nominal 240) after `RDY` rises. `RDY` must fall 0 to 300 ticks (nominal 100) after the first falling edge of the exchange. It then stays low, and rises again only after `transact` was called for the next exchange and the present exchange is over (section 7). So `RDY` rises once and falls once per exchange. It may take as long as it likes to rise, but the whole run of 12 exchanges must end within 900,000 ticks.

## 2. Coding

Data travels in **groups**. A group carries one nibble (4 bits) in four slots of 60 ticks, followed by a fifth slot, the **hinge**. Level 1 is a 1, level 0 is a 0. The most significant bit of the nibble comes first. The hinge has the **opposite level of the slot before it** (the least significant bit), so every group has an edge at the start of its hinge: the **hinge edge**.

Example: nibble 9 is sent as levels 1, 0, 0, 1, then hinge 0. Nibble 4 is 0, 1, 0, 0, then hinge 1.

Numbers longer than a nibble are sent **lowest nibble first**. This holds for 16-bit numbers (4 nibbles), bytes (2 nibbles) and the check (2 nibbles).

A message, in either direction, is: **mark, gap, groups, tail**.

- **Mark:** `LINE` low. Its length differs between the directions. The rising edge that ends it counts as a hinge edge.
- **Gap:** one slot high, following the mark.
- **Groups:** without pauses.
- **Tail:** after the hinge slot of the last group, one slot low; then the sender lets `LINE` go. The rising edge that ends the tail is the **last edge** of the message, always.

### Times inside a message

Every edge is timed from the **latest hinge edge** before it (for the first group, the end of the mark). Errors therefore do not add up within a group, but they may add up from group to group, and the receiver has to follow each hinge edge.

| Time | Min | Nominal | Max |
|---|---|---|---|
| Mark of the controller, fall to rise | 468 | 480 | 492 |
| Mark of the device, fall to rise | 378 | 390 | 402 |
| Hinge edge to start of bit slot n (n = 1 to 4), if there is an edge | 60n - 6 | 60n | 60n + 6 |
| Hinge edge to next hinge edge | 294 | 300 | 306 |
| Last hinge edge to start of tail, if there is an edge | 54 | 60 | 66 |
| Last hinge edge to rising edge at the end of the tail | 114 | 120 | 126 |

There are no edges other than these.

## 3. The check

Let n1, n2, n3 ... be all nibbles of the message before the check, in the order sent. The weight of nibble number i is 5i - 2, that is 3, 8, 13, 18, 23, ...

    S = seed + 3*n1 + 8*n2 + 13*n3 + 18*n4 + ...
    check = 240 - (S mod 241)          always 0 to 240

- Seed of a controller message: **90**.
- Seed of a reply: **the check value of the message it answers**. This ties a reply to its request.

Example, a controller message with the nibbles 4, 6, 9, 4, 0, 9, 1, 0, 4, 6, 0, 0:
S = 90 + 12 + 48 + 117 + 72 + 0 + 252 + 33 + 0 + 172 + 288 + 0 + 0 = 1084. 1084 mod 241 = 120. check = 120 = 0x78, sent as the nibbles 8, 7.

## 4. Messages of the controller

Nibbles in order: `to`, `kind`, `turn`, `size`, body (`size` bytes, that is 2 x `size` nibbles), check (2 nibbles).

- `to`: 0 to 14 is one cartridge, 15 means all cartridges.
- `turn`: 0 to 15, any value; echoed in the reply.
- `size`: 0 to 8. It is always the true length, even in a damaged message.

| Kind | Name | Size | Body |
|---|---|---|---|
| 1 | LOOK | 0 | none |
| 6 | DRAW | 4 | `want` (16 bits, 1 to 65535), then `floor` (16 bits, 0 to `want`): the least amount that is of use |
| 9 | FILL | 2 | `amount` (16 bits, 1 to 65535) |
| 12 | NOTE | 1 to 8 | free bytes |
| any other | unknown | 0 to 8 | anything |

Only a NOTE is ever sent to 15.

## 5. What the device does

Decide in this order:

1. **Cut.** The controller may stop in the middle of a message: it lets `LINE` go for good, 90 to 210 ticks (nominal 150) after the latest hinge edge, that is in the first three bit slots of some group other than the first. The last low pulse may be cut short by this to any length. That group then has no hinge edge, because `LINE` stays high. The device does not reply.
2. **Damaged.** The check does not fit. The device does not reply, whatever `to` says.
3. **Other.** `to` is neither the device's `id` nor 15. The device does not reply. (Nobody else replies either: the controller is probing empty bays.)
4. **To all** (`to` = 15). The device takes the bytes of the NOTE and does not reply.
5. **To this device** (`to` = `id`). The device replies.

With `stock`, `reserve`, `cap` and `lot` from the exchange dict, the reply is:

| Kind | Rule | Verdict | `moved` | `new` | Reply size | Reply body |
|---|---|---|---|---|---|---|
| LOOK | | DONE | 0 | `stock` | 4 | `stock`, `lot` |
| DRAW, free = `stock` - `reserve` | `want` <= free | DONE | `want` | `stock` - `moved` | 4 | `moved`, `new` |
| | `want` > free and `floor` <= free | PART | free | `stock` - `moved` | 4 | `moved`, `new` |
| | `floor` > free | DENY | 0 | `stock` | 4 | `moved`, `new` |
| FILL, room = `cap` - `stock` | `amount` <= room | DONE | `amount` | `stock` + `moved` | 4 | `moved`, `new` |
| | `amount` > room | PART | room | `stock` + `moved` | 4 | `moved`, `new` |
| NOTE | | DONE | 0 | `stock` | 0 | none |
| unknown | | HUH | 0 | `stock` | 0 | none |

All numbers in reply bodies have 16 bits. Verdict codes: **DONE = 3, PART = 5, DENY = 10, HUH = 12**.

Nibbles of a reply in order: `from` (the device's `id`), `verdict`, `turn` (as received), `size` (in bytes), body, check (2 nibbles, seed as in section 3).

| Time | Min | Nominal | Max |
|---|---|---|---|
| Last edge of the controller's message to the falling edge that starts the mark of the reply | 72 | 108 | 144 |

## 6. The nod

After every reply the controller may nod: one low pulse on `LINE`. The nod may come or be missing after a reply to any kind of message and with any verdict.

| Time | Min | Nominal | Max |
|---|---|---|---|
| Last edge of the reply to the falling edge of the nod | 72 | 108 | 144 |
| Length of the nod, fall to rise | 108 | 120 | 132 |

If the nod comes, the exchange is **sealed**: `moved` and `new` are valid. If `LINE` stays high for 240 ticks after the last edge of the reply, the exchange is not sealed and nothing has moved. The device never answers a nod.

## 7. When an exchange is over

| Case | Over |
|---|---|
| cut | when `LINE` has been high for 360 ticks since its last rising edge |
| damaged, other, to all | at the last edge of the controller's message |
| replied, sealed | at the rising edge of the nod |
| replied, not sealed | 240 ticks after the last edge of the reply |

`transact` must not return before the exchange is over, even if its result is already certain. There is no upper limit on how much later it returns. After every case, errors included, the next exchange is handled as usual.

## 8. The exchange dict

The controller carries out one message per exchange. Every value may differ from exchange to exchange; the device carries nothing over from the exchange before.

| Key | Type | Range |
|---|---|---|
| `id` | int | 0 to 14 |
| `stock` | int | 1 to 65534 |
| `reserve` | int | 0 to `stock` - 1 |
| `cap` | int | `stock` + 1 to 65535 |
| `lot` | int | 0 to 65535 |

## 9. Return value of `transact`

Always a dict with exactly the keys shown. All values are int except `event` (str) and `data` (list of int).

| Case | Return value |
|---|---|
| cut | `{"event": "cut", "groups": g}`, g = number of whole groups (hinge edge included) received before the stop |
| damaged | `{"event": "damaged"}` |
| other | `{"event": "other", "to": to}` |
| to all | `{"event": "heard", "turn": turn, "data": [bytes of the NOTE in the order received]}` |
| replied | `{"event": "served", "kind": kind, "turn": turn, "verdict": verdict code sent, "moved": m, "stock": s, "sealed": 1 or 0, "data": d}` |

For "served": if sealed, m = `moved` and s = `new`; if not sealed, m = 0 and s = `stock` from the exchange dict. `verdict` is the code that was sent, in both cases. d is the list of bytes for a NOTE, sealed or not, and `[]` for every other kind, unknown kinds included.

## 10. A complete exchange, nominal times

Exchange dict: `{"id": 4, "stock": 500, "reserve": 120, "cap": 2000, "lot": 777}`. The controller sends DRAW, turn 9, `want` 400 (0x0190), `floor` 100 (0x0064).

Controller's nibbles: 4, 6, 9, 4 | 0, 9, 1, 0 | 4, 6, 0, 0 | 8, 7 (the check of section 3).

free = 500 - 120 = 380. 400 > 380 and 100 <= 380, so PART: `moved` = 380 (0x017C), `new` = 120 (0x0078).

Reply before the check: 4, 5, 9, 4 | 12, 7, 1, 0 | 8, 7, 0, 0.
S = 120 + 12 + 40 + 117 + 72 + 276 + 196 + 33 + 0 + 344 + 336 + 0 + 0 = 1546. 1546 mod 241 = 100. check = 140 = 0x8C, sent as 12, 8.

| Tick | Event |
|---|---|
| 0 | `LINE` falls: mark of the controller |
| 100 | the device lowers `RDY` |
| 480 | `LINE` rises: end of mark, gap begins |
| 540 | first group, nibble 4: levels 0, 1, 0, 0 from ticks 540, 600, 660, 720 |
| 780 | hinge edge of the first group (rising) |
| 840 | second group begins |
| 4680 | hinge edge of the 14th and last group |
| 4740 | tail begins (low) |
| 4800 | `LINE` rises: last edge of the message |
| 4908 | the device pulls `LINE` low: mark of the reply |
| 5298 | end of the mark of the reply |
| 9498 | hinge edge of the 14th and last group of the reply |
| 9558 | tail begins (low) |
| 9618 | the device lets `LINE` go: last edge of the reply |
| 9726 | nod begins |
| 9846 | nod ends; the exchange is over |

`transact` returns `{"event": "served", "kind": 6, "turn": 9, "verdict": 5, "moved": 380, "stock": 120, "sealed": 1, "data": []}`.
