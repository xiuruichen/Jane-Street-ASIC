# SPINDLE: the cartridge link of a dosing machine

## 1. Purpose
A dosing machine (the **station**) talks to a smart supply cartridge (the **device**, which you build). The station asks who the cartridge is, asks it to release an amount of its contents, reads parts of its label, or tells it something. The cartridge decides by itself how much it releases: it never goes below its reserve.

The station starts every exchange. An exchange is one message from the station (the **call**) and, except after a TELL, one message from the device (the **reply**).

One tick is 1/60 microsecond. All times are in ticks. Numbers starting with 0x are hexadecimal.

## 2. Wires

| Name | Kind | Driven by | Idle level |
|---|---|---|---|
| `LINE` | `od` (shared, pull-up) | both; each side only pulls it low or lets it go | 1 (nobody pulls) |
| `RDY` | `out` | device only, always | 0 |

There is no clock wire. From the end of its setup the device keeps `RDY` at 0 and does not pull `LINE`, except as described below.

## 3. Course of an exchange
1. `transact` is called for the exchange. When the device has all values loaded and is listening, it raises `RDY`. It never raises `RDY` before this call.
2. The station sends the call. `RDY` stays high until the first falling edge of the call, then goes low within time T2. It stays low until the device is ready for the next exchange, after the next call of `transact`. So `RDY` rises once and falls once per exchange.
3. After a WHO, TAKE or PEEK the device sends its reply, starting within the window T3. After a TELL it sends nothing.
4. The exchange is over with the last rising edge of the reply or, for a TELL, with the last rising edge of the call. `transact` must not return before that edge, not even when the result is already known, for example during the closing mark. This holds for every exchange, the last one included. There is no upper limit on how much later it returns, apart from the limit for all exchanges together given below.

The device pulls `LINE` low only inside its reply. It never does so during a call, after a TELL or between exchanges.

Any pause between exchanges is allowed. The station waits for `RDY` without a limit of its own, but all exchanges together must be finished within 900,000 ticks.

## 4. Times

| Time | Kept by | Measured from | to | min | nominal | max |
|---|---|---|---|---|---|---|
| T1 start of call | station | rising edge of `RDY` | first falling edge of the call | 60 | 400 | 2000 |
| T2 `RDY` release | device | first falling edge of the call | falling edge of `RDY` | 0 | 200 | 400 |
| T3 reply delay | device | last rising edge of the call | first falling edge of the reply | 120 | 300 | 480 |
| Opening mark, `LINE` low | sender | falling edge | next rising edge | 292 | 300 | 308 |
| Interval S | sender | any edge of `LINE` | next edge | 52 | 60 | 68 |
| Interval M | sender | any edge of `LINE` | next edge | 92 | 100 | 108 |
| Interval L | sender | any edge of `LINE` | next edge | 132 | 140 | 148 |
| Closing mark, `LINE` low | sender | falling edge | next rising edge | 192 | 200 | 208 |

The marks and intervals are the same for calls and replies. Every single interval keeps its own limits.

## 5. Coding
A message is an unbroken row of intervals. `LINE` changes its level at the end of each one:

1. **opening mark**: low
2. **reference interval**: high, always of length M
3. **bit intervals**: one per bit, alternately low and high, the first one low
4. **closing mark**: low. Its rising edge ends the message, and `LINE` stays released.

A bit is not given by the length of its interval, but by the **step from the length of the interval before it**. The three lengths form a ring S → M → L → S:

| Previous interval | bit 0 (one step forward) | bit 1 (one step back) |
|---|---|---|
| S | M | L |
| M | L | S |
| L | S | M |

Two neighbouring intervals therefore never have the same length. The interval before the first bit is the reference interval (M). The ring runs on through the whole message and does not restart at byte borders.

Within a byte the **least significant bit is sent first**. The bytes are sent in the order given below. Numbers of two bytes are sent **high byte first**. A message holds whole bytes only, so its last bit interval is always high. The closing mark, not a length field, shows where a message ends.

Example: byte 0x25 as the first byte of a message has the bits 1 0 1 0 0 1 0 0 in the order of sending. Its intervals are S low, M high, S low, M high, L low, M high, L low, S high.

## 6. Messages
Every message is: **head** (1 byte), **body** (0 to 8 bytes), **check** (2 bytes: P, then Q).

Head of a call = 4 × tag + kind. The tag (0 to 63) is chosen freely by the station for each call.
Head of a reply = head of the call with all 8 bits inverted (head XOR 0xFF).

| Kind | Name | Body of the call | Body of the reply |
|---|---|---|---|
| 0 | WHO | none | `lot` (2 bytes), `model` (1 byte) |
| 1 | TAKE | asked (2 bytes, 1 to 4095) | granted (2 bytes), left (2 bytes) |
| 2 | PEEK | 1 byte: 16 × count + first; first 0 to 7, count 1 to 8 | count bytes of `label` |
| 3 | TELL | 1 to 6 bytes of any value | no reply at all |

**TAKE.** available = `stock` − `reserve`, or 0 if `reserve` is larger than `stock`. granted = the smaller of asked and available; it can be 0. left = `stock` − granted. A reply is sent in every case, also when granted is 0. The device does not carry the stock over to later exchanges: each exchange uses the `stock` of its own dict.

**PEEK.** The reply holds `label[first]`, `label[first + 1]` and so on, count bytes in all. After `label[7]` comes `label[0]`.

## 7. Check
P and Q are 8-bit numbers. For each byte b of head and body, in the order of sending:

1. P = (P + b) mod 256, then P is rotated left by 3 bits
2. Q = Q XOR P (with the new P), then Q is rotated left by 1 bit

Rotated left means that the bits pushed out at the top come back in at the bottom.

- **Call:** start with P = 0x5A, Q = 0xC3.
- **Reply:** start with the P and Q that were sent as the check of the call being answered. This ties a reply to its call.

Example, the call 0x25 0x01 0x2C:

| b | P + b | P | Q XOR P | Q |
|---|---|---|---|---|
| start | | 0x5A | | 0xC3 |
| 0x25 | 0x7F | 0xFB | 0x38 | 0x70 |
| 0x01 | 0xFC | 0xE7 | 0x97 | 0x2F |
| 0x2C | 0x13 | 0x98 | 0xB7 | 0x6F |

The check is 0x98 0x6F.

## 8. Errors
SPINDLE has no error handling. The station sends only complete, correct calls as described here, with a correct check and with times inside the limits. The device need not verify the check of a call. There are no repeats, no refusals and no error messages. Damaged calls do not occur, and nothing is laid down for them.

## 9. The exchange dict
Every exchange has all of these keys. It does not say which call will come.

| Key | Value |
|---|---|
| `lot` | int, 0 to 65535 |
| `model` | int, 0 to 255 |
| `stock` | int, 0 to 4095 |
| `reserve` | int, 0 to 4095; may be equal to or larger than `stock` |
| `label` | list of 8 ints, each 0 to 255 |

## 10. What `transact` returns
A dict with exactly these keys:

| Call | Return value |
|---|---|
| WHO | `{"kind": "who", "tag": tag}` |
| TAKE | `{"kind": "take", "tag": tag, "asked": asked, "granted": granted}` |
| PEEK | `{"kind": "peek", "tag": tag, "first": first, "count": count}` |
| TELL | `{"kind": "tell", "tag": tag, "text": [all body bytes in the order received]}` |

`kind` is a str, `text` is a list of ints, and all other values are ints.

## 11. A complete exchange
Dict: `{"lot": 4660, "model": 7, "stock": 500, "reserve": 260, "label": [1, 2, 3, 4, 5, 6, 7, 8]}`

1. The device raises `RDY`. 400 ticks later the station pulls `LINE` low.
2. Call: TAKE, tag 9, asked 300. Head = 4 × 9 + 1 = 0x25. Bytes: **0x25 0x01 0x2C 0x98 0x6F**.
   On `LINE`: 300 low, 100 high, then 60 low, 100 high, 60 low, 100 high, 140 low, 100 high, 140 low, 60 high (these eight are 0x25), then the other 32 bit intervals, then 200 low. `RDY` goes low 200 ticks after the first falling edge.
3. The device works out available = 500 − 260 = 240, granted = 240 (0x00F0), left = 260 (0x0104).
4. 300 ticks after the last rising edge of the call the reply begins. Head = 0x25 XOR 0xFF = 0xDA. The check starts with P = 0x98, Q = 0x6F and becomes, byte by byte, (0x93, 0xF9), (0x9C, 0xCA), (0x64, 0x5D), (0x2B, 0xEC), (0x79, 0x2B). Bytes: **0xDA 0x00 0xF0 0x01 0x04 0x79 0x2B**.
   On `LINE`: 300 low, 100 high, then 140 low, 100 high, 140 low, 100 high, 60 low, 100 high, 60 low, 140 high (these eight are 0xDA), then the other 48 bit intervals, then 200 low.
5. `transact` returns `{"kind": "take", "tag": 9, "asked": 300, "granted": 240}`. `RDY` stays low until the next exchange is prepared.
