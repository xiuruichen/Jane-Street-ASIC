# Trefoil: link between an analyser and its reagent caddy

## Purpose
A laboratory analyser (the **controller**) works with a plug-in **caddy** that holds four reagent slots. The controller asks how much is left, draws an amount, surveys the whole caddy or leaves a notice. You build the caddy, "the device". There is no clock wire. Data are carried by the lengths of the intervals between edges, with three lengths taking turns.

All times are in ticks; 60 ticks are 1 microsecond. Numbers are decimal.

## Wires
| name | kind | driven by | idle level | use |
|---|---|---|---|---|
| ASK | in | controller | 0 | requests |
| TELL | out | device | 0 | replies |
| RDY | out | device | 0 | high: the device is ready for the next request |

From the end of its setup on, the device drives TELL and RDY all the time. TELL moves only to send a reply.

## Coding (the same on ASK and TELL)
An *interval* is the time from one edge of a wire to the next edge, rising or falling, of the same wire. The level during an interval carries no data.

| interval | minimum | nominal | maximum |
|---|---|---|---|
| S (short) | 40 | 48 | 56 |
| M (middle) | 72 | 80 | 88 |
| L (long) | 104 | 112 | 120 |
| K (mark) | 164 | 176 | 188 |

Every bit is one interval, S, M or L. The bit says how the length changes from the interval before it:

- bit **0** steps forward: S→M, M→L, L→S
- bit **1** steps backward: S→L, L→M, M→S

For the first bit of a frame, the interval before it counts as **M** (the mark is not used for this). So two successive bit intervals never have the same length, and the first bit interval is never M. If either happens, once or several times, the frame is damaged, even if the check bits would fit with the equal lengths read as 0 or as 1. A first bit interval of M is damage by itself, also when no two neighbouring bit intervals are equal.

## Frame
From idle (low): a rising edge, the **opening mark** K (high), the data bits, 7 check bits, the **closing mark** K (high), and the falling edge that ends it. The wire then stays low. As the closing mark is high, the total number of data and check bits is always odd, and the number of data bits is always even.

The data bits are the fields of the message in the order given below, without gaps. Every field is sent with its **least significant bit first**.

## Check bits
Number the data bits 0, 1, 2, ... in the order they are sent. After them come A0, A1, A2, B0, B1, B2, B3, in this order.

- **A***j* covers all data bits *i* with *i* mod 3 = *j*. The number of ones among these bits and A*j* together is **even**.
- **B***j* covers all data bits *i* with (*i* div 3) mod 4 = *j*. The number of ones among these bits and B*j* together is **odd**. (If a B*j* covers no data bit, it is 1.)

**Example.** COUNT request, kind 3, tag 5, slot 2. Data bits: `1100 1010 01`.

- A0 covers bits 0, 3, 6, 9 = 1,0,1,1 → A0 = 1. A1 covers 1, 4, 7 = 1,1,0 → 0. A2 covers 2, 5, 8 = 0,0,0 → 0.
- B0 covers bits 0–2 = 1,1,0 → B0 = 1. B1 covers 3–5 = 0,1,0 → 0. B2 covers 6–8 = 1,0,0 → 0. B3 covers bit 9 = 1 → 0.
- Check bits as sent: `100 1000`.

## Requests (controller to device)
Every request starts with kind (4 bits) and tag (4 bits, 0–15, chosen by the controller).

| request | kind | fields after kind and tag | data bits |
|---|---|---|---|
| COUNT | 3 | slot (2) | 10 |
| DRAW | 5 | slot (2), amount (12) | 22 |
| SURVEY | 9 | none | 8 |
| NOTICE | 14 | note (16) | 24 |

The slots are numbered 0 to 3, so every value of the slot field is a slot.

## Replies (device to controller)
| reply | fields in order (bits) | data bits |
|---|---|---|
| to COUNT | status = 10 (4), tag (4), left (12) | 20 |
| to DRAW | status = 10 (4), tag (4), left (12) | 20 |
| to SURVEY | status = 10 (4), tag (4), lot (16), stock of slot 0 (12), slot 1 (12), slot 2 (12), slot 3 (12) | 72 |
| refusal | status = 6 (4), tag (4), reason (4), detail (12) | 24 |

The tag is that of the request, except in a refusal with reason 1, where it is 0. For COUNT, left is the stock of the slot. For DRAW, left is the stock of the slot minus amount.

## What the device does with a request
The first line that applies decides:

| case | reaction |
|---|---|
| 1. Damaged: a bit interval has the same length as the one before it (the first: is M), or any check bit is wrong | refusal, tag 0, reason 1, detail 0 |
| 2. Kind is not 3, 5, 9 or 14 | refusal, reason 2, detail = kind |
| 3. The number of data bits is not the one in the table for this kind (also for NOTICE) | refusal, reason 3, detail = number of data bits received (check bits not counted) |
| 4. DRAW with amount greater than the stock of the slot | refusal, reason 4, detail = stock of the slot |
| 5. NOTICE | **no reply**: TELL stays low |
| 6. COUNT, DRAW or SURVEY | the reply from the table above |

An amount of 0, or one equal to the stock, is allowed. A damaged request is always answered, whatever its kind seems to be.

The controller guarantees that every request, damaged or not, has both marks, has an even number of 8 to 28 data bits followed by 7 check bits, and has only intervals within the ranges of the coding table. Nothing else happens on ASK. It never sends while a reply may still come.

## Times of an exchange
| time | measured from → to | minimum | nominal | maximum |
|---|---|---|---|---|
| start | RDY rises → first rising edge of the request | 100 | 400 | 1500, or later if the controller is busy |
| RDY release | first rising edge of the request → RDY falls | 0 | 100 | 400 |
| reply | falling edge that ends the request → first rising edge of the reply | 30 | 90 | 150 |

These times apply to all replies, refusals included. The device waits for the request without a time limit. The controller waits for RDY without a limit of its own, but a whole run of 12 exchanges must be over within 1,200,000 ticks.

## RDY
RDY rises once for each exchange, only after `transact` was called for it and with all its values loaded. It stays high until the request begins, falls as given above, and stays low until the next exchange is prepared. After the last exchange it stays low.

## Exchange dict (given to `transact`)
| key | value |
|---|---|
| `"lot"` | int, 0 to 65535: lot number of the caddy |
| `"stock"` | list of 4 ints, each 0 to 4095: stock of slots 0 to 3 at the start of this exchange |

Every exchange uses only its own dict. A DRAW does not carry over to later exchanges.

One call of `transact` serves exactly one request. The exchange is over with the falling edge that ends the reply, or, after a NOTICE, with the falling edge that ends the request. `transact` must not return before that edge, in any exchange, and RDY must not rise for the next exchange before it.

## Return value of `transact`
A dict with exactly these keys. All values are ints except `"event"`, which is a str.

| case | return value |
|---|---|
| COUNT answered | `{"event": "count", "tag": tag, "slot": slot, "left": left}` |
| DRAW answered | `{"event": "draw", "tag": tag, "slot": slot, "amount": amount, "left": left}` |
| SURVEY answered | `{"event": "survey", "tag": tag}` |
| NOTICE | `{"event": "notice", "tag": tag, "note": note}` |
| any refusal | `{"event": "refused", "tag": tag, "reason": reason, "detail": detail}`, with the values sent in the refusal (so tag is 0 for reason 1) |

## A complete exchange
Dict: `{"lot": 4660, "stock": [12, 4000, 300, 0]}`. `transact` is called, RDY rises, and 400 ticks later the controller sends COUNT, tag 5, slot 2:

- bits: `1100 1010 01 100 1000`
- intervals: K, S L S M, S M S M, L M, S M L, M L S M, K
- nominal length 1648 ticks, from the first rising to the last falling edge

RDY falls about 100 ticks after the first rising edge. About 90 ticks after the last falling edge of ASK the device starts its reply on TELL, with status 10, tag 5, left 300:

- data bits: `0101 1010 0011 0100 1000`; check bits A = `011`, B = `1001`
- intervals: K, L M L M, S M S M, L S L M, L M L S, L S M L, S L M, S M L M, K
- nominal length 2608 ticks

`transact` returns `{"event": "count", "tag": 5, "slot": 2, "left": 300}`.
