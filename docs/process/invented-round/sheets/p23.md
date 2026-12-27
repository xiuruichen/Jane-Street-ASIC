# Larder Link

## 1. Purpose

A dosing machine (the **device**) offers a recipe record to a smart ingredient cassette (the **peer**). A record is a list of 4 to 8 portions. The cassette does not take the record blindly: it either says that it already holds a record for that slot, or it pulls the ranges of portions that it is missing, in any order, and then hands out a receipt which the device must seal.

All times are in ticks (60 ticks = 1 microsecond). All numbers travel as octal digits (0 to 7). There are no bytes.

## 2. Wires

| Name | Kind | Driven by | Idle | Use |
|---|---|---|---|---|
| `BAY` | out | device | 0 | high during an exchange |
| `UP` | out | device | 0 | frames from device to peer |
| `DOWN` | in | peer | 0 | frames from peer to device |

From the end of its setup on, the device keeps `BAY` and `UP` at 0 except as described below. There is no ready wire and no clock wire.

## 3. Coding of digits

`UP` and `DOWN` use the same coding. The information is in the length of each level, measured from one edge to the next edge of the same wire.

| Length | Min | Nominal | Max | Weight |
|---|---|---|---|---|
| short | 40 | 48 | 56 | 0 |
| mid | 72 | 80 | 88 | 1 |
| long | 104 | 112 | 120 | 2 |
| tail (high only) | 152 | 160 | 168 | - |

A **pair** is one high level followed by one low level. Its value is `3 * weight(high) + weight(low)`:

| Value | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|---|---|---|
| High | short | short | short | mid | mid | mid | long | long | long |
| Low | short | mid | long | short | mid | long | short | mid | long |

Values 0 to 7 are digits. Value 8 (long, long) is the **fence**; it occurs only at the start of a frame.

## 4. Frame

```
fence | kind (1 digit) | fields | check (3 digits) | tail
```

- The wire is low before the frame. The **first edge** of the frame is the rising edge of the fence.
- The tail is a single high level. The **last edge** of the frame is the falling edge that ends the tail. The wire then stays low.
- Pairs follow each other without any pause.
- A field of several digits is sent with its **most significant digit first**. Example: 300 in three digits is 4, 5, 4.

| Kind | Name | From | Fields after the kind digit, in this order |
|---|---|---|---|
| 1 | ASK | device | slot (2 digits), edition (3 digits), top (1 digit) |
| 2 | GIVE | device | offset (1 digit), count (1 digit), then `count` portions (3 digits each) |
| 3 | SEAL | device | seal (3 digits) |
| 4 | PULL | peer | offset (1 digit), count (1 digit) |
| 5 | KEEP | peer | receipt (3 digits) |
| 6 | HELD | peer | stored edition (3 digits) |

- `top` is the number of portions minus 1 (3 to 7).
- `offset` is the index of the first portion wanted, counted from 0. `count` is 1 to 4. `offset + count` is never more than the number of portions.
- `seal` is the bitwise exclusive-or of the receipt just received and the edition of this exchange, as 9-bit numbers.

## 5. Check rule

The check has three registers `a`, `b`, `c`, each 0 to 7. Start values:

| Frame sent by | a | b | c |
|---|---|---|---|
| device | 5 | 2 | 7 |
| peer | 3 | 6 | 1 |

For each digit `d` from the kind digit to the last field digit, in the order sent (the fence is not included):

```
a_new = (b + 3*d + 1) mod 8
b_new = c XOR a_new
c_new = (a + b_new) mod 8        (a is the value before this step)
```

Then all three registers take their new values. The check digits are the final `a`, `b`, `c`, sent in this order.

**Example.** ASK with slot 19 (digits 2 3), edition 300 (4 5 4) and 5 portions (top 4). Digits: 1 2 3 4 5 4 4.

| Digit | a | b | c |
|---|---|---|---|
| start | 5 | 2 | 7 |
| 1 | 6 | 1 | 6 |
| 2 | 0 | 6 | 4 |
| 3 | 0 | 4 | 4 |
| 4 | 1 | 5 | 5 |
| 5 | 5 | 0 | 1 |
| 4 | 5 | 4 | 1 |
| 4 | 1 | 0 | 5 |

The check digits are 1, 0, 5.

## 6. The exchange

1. After `transact` is called, the device raises `BAY`, and not before. The peer waits for this for 120,000 ticks after the call and then gives up.
2. The device sends **ASK**.
3. The peer sends one answer. What the device does next depends on it:
   - **PULL**: the device sends **GIVE** with the same offset and count and with the portions `offset` to `offset + count - 1`, in rising order of index. Then the peer sends its next answer, and step 3 applies again.
   - **KEEP**: the device sends **SEAL**, then lowers `BAY`. The exchange is over.
   - **HELD**: the device sends **nothing more** and lowers `BAY`. The exchange is over.

HELD comes only as the first answer to ASK. Otherwise there are 1 to 4 PULLs, followed by KEEP. PULLs may come in any order, may overlap or repeat, and need not cover the whole record.

`BAY` stays high without interruption from step 1 to the end of the exchange. `UP` stays low whenever the device is not sending one of the frames named above; in particular it stays low from the last edge of a device frame until the peer's answer is complete. The exchange is over when `BAY` falls. `transact` must not return before the device has driven `BAY` low, in any exchange, the last one included; it may return at the same moment as it does so or at any time later. Any pause between exchanges is allowed; `BAY` and `UP` stay low during it.

### Times

| Time | From | To | Min | Nominal | Max |
|---|---|---|---|---|---|
| Start (device) | rising edge of `BAY` | first edge of ASK | 100 | 200 | 300 |
| Answer (peer) | last edge of ASK or GIVE | first edge of PULL, KEEP or HELD | 200 | 500 | 1500 |
| Reaction to PULL (device) | last edge of PULL | first edge of GIVE | 20 | 80 | 140 |
| Reaction to KEEP (device) | last edge of KEEP | first edge of SEAL | 20 | 80 | 140 |
| Reaction to HELD (device) | last edge of HELD | falling edge of `BAY` | 20 | 80 | 140 |
| Finish (device) | last edge of SEAL | falling edge of `BAY` | 100 | 200 | 300 |

### Errors

This protocol has no error handling. The peer always answers in time, and its frames always have legal lengths, a known kind, legal fields and a correct check. The device need not verify the check of a received frame, and no behaviour is defined for anything else.

## 7. Values handed over and returned

The exchange dict has exactly these keys:

| Key | Value |
|---|---|
| `"slot"` | int, 0 to 63 |
| `"edition"` | int, 0 to 511 |
| `"portions"` | list of 4 to 8 ints, each 0 to 511 |

`transact` returns a dict with exactly these three keys:

| Key | Exchange ended by KEEP | Exchange ended by HELD |
|---|---|---|
| `"outcome"` | the str `"kept"` | the str `"held"` |
| `"value"` | the receipt, int 0 to 511 | the stored edition, int 0 to 511 |
| `"pulls"` | list of ints, one for each PULL in the order received: `8 * offset + count` | the empty list `[]` |

## 8. A complete exchange

Exchange dict: `{"slot": 19, "edition": 300, "portions": [7, 64, 500, 129, 12]}`

| Step | Wire | Digits after the fence (check last) |
|---|---|---|
| `BAY` rises; 200 ticks later: | | |
| ASK | `UP` | 1, 2 3, 4 5 4, 4, check 1 0 5 |
| 500 ticks later: PULL, offset 2, count 2 | `DOWN` | 4, 2, 2, check 3 4 5 |
| 80 ticks later: GIVE, portions 500 and 129 | `UP` | 2, 2, 2, 7 6 4, 2 0 1, check 6 0 4 |
| 500 ticks later: KEEP, receipt 77 | `DOWN` | 5, 1 1 5, check 2 7 4 |
| 80 ticks later: SEAL, 77 XOR 300 = 353 | `UP` | 3, 5 4 1, check 3 1 1 |
| 200 ticks later: `BAY` falls | | |

`transact` returns `{"outcome": "kept", "value": 77, "pulls": [18]}`.

The PULL frame above, at nominal lengths (H = high, L = low):

```
fence     4        2        2        3       4        5        tail
H112 L112 H80 L80  H48 L112 H48 L112 H80 L48 H80 L80  H80 L112 H160
```

If the peer had answered the ASK with HELD and stored edition 299 (digits 6, 4 5 3, check 3 5 3), `BAY` would fall 80 ticks after the last edge of HELD, `UP` would stay low, and `transact` would return `{"outcome": "held", "value": 299, "pulls": []}`.
